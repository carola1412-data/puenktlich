"""Export the mart as one compact JSON file for the static page (GitHub Pages).

The browser does the last bit of aggregation, so the file holds *counts*, never ratios, and
three small tables:

``hourly``      day x product x event type x hour. Drives the headline figures, the hour-of-day
                chart and the weekday x hour heatmap, for any product filter.
``lines``       one row per line over the whole window (lines with too few measurements dropped).
``line_hours``  hour-of-day profile of the busiest lines, so one line can be compared with all.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import duckdb

from . import config
from .transform import product_sql

SOURCE = (
    "opentransportdata.swiss, Ist-Daten (actual data) v2, published by SBB and partners. "
    "Open use, source must be cited."
)

HOURLY_COLS = ["day", "product", "event", "hour", "events", "cancelled", "measured", "on_time",
               "late", "delay_s"]  # fmt: skip
LINE_COLS = ["line", "product", "event", "events", "cancelled", "measured", "on_time", "late",
             "delay_s"]  # fmt: skip
LINE_HOUR_COLS = ["line", "event", "hour", "measured", "on_time", "late", "delay_s"]


def _mart() -> str:
    pattern = str(config.mart_dir() / "*" / "*.parquet").replace("'", "''")
    return f"read_parquet('{pattern}', hive_partitioning=true)"


def _rows(con, sql: str, params: list) -> list[list]:
    out = []
    for row in con.execute(sql, params).fetchall():
        out.append([v.isoformat() if isinstance(v, dt.date) else v for v in row])
    return out


def build_payload(
    days: int = 30, demo: bool = False, top_lines: int = 400, min_line_measured: int = 20
) -> dict:
    if not any(config.mart_dir().glob("*/*.parquet")):
        raise RuntimeError(f"No mart data in {config.mart_dir()}. Run `puenktlich build` first.")
    con = duckdb.connect()
    mart = _mart()
    end = con.execute(f"SELECT max(operating_day) FROM {mart}").fetchone()[0]
    start = end - dt.timedelta(days=days - 1)
    window = [start, end]

    hourly = _rows(
        con,
        f"""
        SELECT operating_day, {product_sql("product")} AS product, event_type, hour,
               sum(n_events)::BIGINT, sum(n_cancelled)::BIGINT, sum(n_measured)::BIGINT,
               sum(n_on_time)::BIGINT, sum(n_late)::BIGINT, sum(sum_delay_s)::BIGINT
        FROM {mart} WHERE operating_day BETWEEN ? AND ?
        GROUP BY ALL ORDER BY 1, 2, 3, 4
        """,
        window,
    )

    lines = _rows(
        con,
        f"""
        SELECT line_key, arg_max({product_sql("product")}, n_measured), event_type,
               sum(n_events)::BIGINT, sum(n_cancelled)::BIGINT, sum(n_measured)::BIGINT,
               sum(n_on_time)::BIGINT, sum(n_late)::BIGINT, sum(sum_delay_s)::BIGINT
        FROM {mart} WHERE operating_day BETWEEN ? AND ?
        GROUP BY line_key, event_type
        HAVING sum(n_measured) >= ?
        ORDER BY 3, 1
        """,
        [*window, min_line_measured],
    )

    line_hours = _rows(
        con,
        f"""
        WITH win AS (
            SELECT * FROM {mart} WHERE operating_day BETWEEN ? AND ?
        ),
        busiest AS (
            SELECT line_key, event_type FROM (
                SELECT line_key, event_type, sum(n_measured) AS m,
                       row_number() OVER (PARTITION BY event_type ORDER BY sum(n_measured) DESC,
                                          line_key) AS rnk
                FROM win GROUP BY line_key, event_type
            ) WHERE rnk <= ? AND m > 0
        )
        SELECT w.line_key, w.event_type, w.hour, sum(w.n_measured)::BIGINT,
               sum(w.n_on_time)::BIGINT, sum(w.n_late)::BIGINT, sum(w.sum_delay_s)::BIGINT
        FROM win w JOIN busiest b USING (line_key, event_type)
        GROUP BY ALL ORDER BY 2, 1, 3
        """,
        [*window, top_lines],
    )

    days_present = con.execute(
        f"SELECT count(DISTINCT operating_day) FROM {mart} WHERE operating_day BETWEEN ? AND ?",
        window,
    ).fetchone()[0]

    return {
        "meta": {
            "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
            "days_present": days_present,
            "on_time_minutes": config.ON_TIME_THRESHOLD_S // 60,
            "late_minutes": config.LATE_THRESHOLD_S // 60,
            "min_line_measured": min_line_measured,
            "demo": demo,
            "source": SOURCE,
        },
        "hourly": {"cols": HOURLY_COLS, "rows": hourly},
        "lines": {"cols": LINE_COLS, "rows": lines},
        "line_hours": {"cols": LINE_HOUR_COLS, "rows": line_hours},
    }


def export(out_dir: Path, **kwargs) -> Path:
    payload = build_payload(**kwargs)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "dashboard.json"
    path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    return path
