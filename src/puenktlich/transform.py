"""Raw Ist-Daten CSV -> typed stop events (staging) -> delay aggregates (mart).

Layers
------
raw      one CSV per operating day, exactly as published (one row per stop of a journey)
staging  one row per scheduled stop *event* (an arrival or a departure), typed and cleaned,
         Parquet partitioned by operating day
mart     counts and delay sums per day x line x hour x event type, ready for the dashboard
"""

from __future__ import annotations

import datetime as dt
import shutil
from collections.abc import Iterable
from pathlib import Path

import duckdb

from . import config

REQUIRED_COLUMNS = (
    "BETRIEBSTAG",
    "FAHRT_BEZEICHNER",
    "BETREIBER_ID",
    "BETREIBER_ABK",
    "PRODUKT_ID",
    "LINIEN_ID",
    "LINIEN_TEXT",
    "VERKEHRSMITTEL_TEXT",
    "ZUSATZFAHRT_TF",
    "FAELLT_AUS_TF",
    "BPUIC",
    "HALTESTELLEN_NAME",
    "ANKUNFTSZEIT",
    "AN_PROGNOSE",
    "AN_PROGNOSE_STATUS",
    "ABFAHRTSZEIT",
    "AB_PROGNOSE",
    "AB_PROGNOSE_STATUS",
    "DURCHFAHRT_TF",
)


def _lit(value: str | Path) -> str:
    """SQL string literal (paths cannot be bound as parameters inside COPY)."""
    return "'" + str(value).replace("'", "''") + "'"


def _read_csv(path: Path, delimiter: str | None) -> str:
    delim = f", delim={_lit(delimiter)}" if delimiter else ""
    return f"read_csv({_lit(path)}, header=true, all_varchar=true{delim})"


def check_schema(con: duckdb.DuckDBPyConnection, path: Path, delimiter: str | None) -> None:
    """Fail early and clearly if the file does not look like Ist-Daten."""
    cols = {
        r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {_read_csv(path, delimiter)}").fetchall()
    }
    missing = [c for c in REQUIRED_COLUMNS if c not in cols]
    if missing:
        raise ValueError(
            f"{path.name}: missing expected columns {missing}. "
            "Wrong delimiter (try --delimiter ';') or a changed file format?"
        )


def _ts(col: str) -> str:
    """Parse 'DD.MM.YYYY HH:MM[:SS]' (empty -> NULL)."""
    v = f"NULLIF(trim({col}), '')"
    return f"coalesce(try_strptime({v}, '%d.%m.%Y %H:%M:%S'), try_strptime({v}, '%d.%m.%Y %H:%M'))"


def _status(col: str) -> str:
    """Normalise a forecast status to the English names; empty means FORECAST per the docs."""
    cases = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in config.STATUS_ALIASES.items())
    base = f"upper(coalesce(NULLIF(trim({col}), ''), 'FORECAST'))"
    return f"CASE {base} {cases} ELSE {base} END"


def _bool(col: str) -> str:
    return f"lower(coalesce(trim({col}), '')) = 'true'"


def product_sql(col: str) -> str:
    """Product (transport type) with one spelling: the feed has both 'BUS' and 'Bus'."""
    v = f"trim({col})"
    return (
        f"CASE WHEN NULLIF({v}, '') IS NULL THEN 'Unknown' "
        f"ELSE upper(left({v}, 1)) || lower(substr({v}, 2)) END"
    )


def events_sql(path: Path, delimiter: str | None = None) -> str:
    """SELECT producing one row per scheduled stop event (arrival or departure)."""
    actual = ", ".join(f"'{s}'" for s in config.ACTUAL_STATUSES)
    one_event = """
        SELECT operating_day, journey_id, operator_id, operator_abbr, product, line_id, line_text,
               transport_text, is_additional, is_cancelled, stop_id, stop_name,
               '{kind}' AS event_type,
               {kind_prefix}_scheduled AS scheduled_ts,
               {kind_prefix}_actual AS actual_ts,
               {kind_prefix}_status AS status
        FROM base
        WHERE NOT is_pass_through AND {kind_prefix}_scheduled IS NOT NULL
    """
    arrivals = one_event.format(kind="arrival", kind_prefix="arr")
    departures = one_event.format(kind="departure", kind_prefix="dep")
    return f"""
    WITH base AS (
        SELECT
            strptime(BETRIEBSTAG, '%d.%m.%Y')::DATE AS operating_day,
            FAHRT_BEZEICHNER AS journey_id,
            BETREIBER_ID AS operator_id,
            BETREIBER_ABK AS operator_abbr,
            {product_sql("PRODUKT_ID")} AS product,
            LINIEN_ID AS line_id,
            LINIEN_TEXT AS line_text,
            VERKEHRSMITTEL_TEXT AS transport_text,
            {_bool("ZUSATZFAHRT_TF")} AS is_additional,
            {_bool("FAELLT_AUS_TF")} AS is_cancelled,
            {_bool("DURCHFAHRT_TF")} AS is_pass_through,
            BPUIC AS stop_id,
            HALTESTELLEN_NAME AS stop_name,
            {_ts("ANKUNFTSZEIT")} AS arr_scheduled,
            {_ts("AN_PROGNOSE")} AS arr_actual,
            {_status("AN_PROGNOSE_STATUS")} AS arr_status,
            {_ts("ABFAHRTSZEIT")} AS dep_scheduled,
            {_ts("AB_PROGNOSE")} AS dep_actual,
            {_status("AB_PROGNOSE_STATUS")} AS dep_status
        FROM {_read_csv(path, delimiter)}
    ),
    events AS ({arrivals} UNION ALL {departures}),
    typed AS (
        SELECT *,
            (NOT is_cancelled AND actual_ts IS NOT NULL AND status IN ({actual})) AS is_measured
        FROM events
    )
    SELECT
        operating_day, journey_id, operator_id, operator_abbr, product, line_id, line_text,
        transport_text,
        concat_ws(' ', operator_abbr, coalesce(NULLIF(trim(line_text), ''), line_id)) AS line_key,
        is_additional, is_cancelled, stop_id, stop_name, event_type,
        scheduled_ts, hour(scheduled_ts) AS hour, actual_ts, status, is_measured,
        CASE WHEN is_measured
             THEN CAST(epoch(actual_ts) - epoch(scheduled_ts) AS INTEGER) END AS delay_s
    FROM typed
    """


def _days_in(con: duckdb.DuckDBPyConnection, path: Path, delimiter: str | None) -> list[dt.date]:
    rows = con.execute(
        f"SELECT DISTINCT strptime(BETRIEBSTAG, '%d.%m.%Y')::DATE AS d "
        f"FROM {_read_csv(path, delimiter)} WHERE d IS NOT NULL ORDER BY d"
    ).fetchall()
    return [r[0] for r in rows]


def build_staging(
    csv_path: Path, delimiter: str | None = None, con: duckdb.DuckDBPyConnection | None = None
) -> list[dt.date]:
    """CSV -> staging Parquet. Re-running a day replaces it. Returns the days written."""
    con = con or duckdb.connect()
    check_schema(con, csv_path, delimiter)
    days = _days_in(con, csv_path, delimiter)
    if not days:
        raise ValueError(f"{csv_path.name}: no rows with a valid BETRIEBSTAG.")

    out = config.staging_dir()
    for day in days:
        shutil.rmtree(out / f"operating_day={day.isoformat()}", ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    con.execute(
        f"COPY ({events_sql(csv_path, delimiter)}) TO {_lit(out)} "
        "(FORMAT parquet, COMPRESSION zstd, PARTITION_BY (operating_day), OVERWRITE_OR_IGNORE)"
    )
    return days


def mart_sql(day: dt.date) -> str:
    on_time, late = config.ON_TIME_THRESHOLD_S, config.LATE_THRESHOLD_S
    pattern = config.staging_dir() / "*" / "*.parquet"
    return f"""
    SELECT
        operating_day, product, operator_abbr, line_key, event_type, hour,
        count(*) AS n_events,
        count(*) FILTER (WHERE is_cancelled) AS n_cancelled,
        count(*) FILTER (WHERE is_measured) AS n_measured,
        count(*) FILTER (WHERE is_measured AND delay_s < {on_time}) AS n_on_time,
        count(*) FILTER (WHERE is_measured AND delay_s >= {late}) AS n_late,
        coalesce(sum(greatest(delay_s, 0)) FILTER (WHERE is_measured), 0)::BIGINT AS sum_delay_s,
        max(delay_s) FILTER (WHERE is_measured) AS max_delay_s
    FROM read_parquet({_lit(pattern)}, hive_partitioning=true)
    WHERE operating_day = DATE '{day.isoformat()}'
    GROUP BY operating_day, product, operator_abbr, line_key, event_type, hour
    """


def build_marts(days: Iterable[dt.date], con: duckdb.DuckDBPyConnection | None = None) -> None:
    """Staging -> mart for the given days. Re-running a day replaces it."""
    con = con or duckdb.connect()
    out = config.mart_dir()
    out.mkdir(parents=True, exist_ok=True)
    for day in days:
        shutil.rmtree(out / f"operating_day={day.isoformat()}", ignore_errors=True)
        con.execute(
            f"COPY ({mart_sql(day)}) TO {_lit(out)} "
            "(FORMAT parquet, COMPRESSION zstd, PARTITION_BY (operating_day), OVERWRITE_OR_IGNORE)"
        )


def build(csv_path: Path, delimiter: str | None = None) -> list[dt.date]:
    """Full path for one raw file: CSV -> staging -> mart."""
    con = duckdb.connect()
    days = build_staging(csv_path, delimiter, con)
    build_marts(days, con)
    return days
