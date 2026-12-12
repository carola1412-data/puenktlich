"""Dashboard queries over the mart. Pure functions returning DataFrames, so they are testable
without Streamlit.

Every ratio is computed from summed counts (never an average of averages), so any filter
combination gives a correct figure.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import duckdb
import pandas as pd

from . import config


@dataclass(frozen=True)
class Filters:
    start: dt.date
    end: dt.date
    event_type: str = "arrival"  # "arrival" or "departure"
    products: tuple[str, ...] = ()  # empty = all
    operators: tuple[str, ...] = ()  # empty = all
    line_key: str | None = None  # restrict to one line


_METRICS = """
    sum(n_events) AS n_events,
    sum(n_measured) AS n_measured,
    100.0 * sum(n_on_time) / nullif(sum(n_measured), 0) AS punctuality_pct,
    100.0 * sum(n_late) / nullif(sum(n_measured), 0) AS late_pct,
    sum(sum_delay_s) / nullif(sum(n_measured), 0) / 60.0 AS mean_delay_min,
    100.0 * sum(n_cancelled) / nullif(sum(n_events), 0) AS cancelled_pct
"""


def connect() -> duckdb.DuckDBPyConnection:
    return duckdb.connect()


def has_data() -> bool:
    return any(config.mart_dir().glob("*/*.parquet"))


def _mart() -> str:
    pattern = str(config.mart_dir() / "*" / "*.parquet").replace("'", "''")
    return f"read_parquet('{pattern}', hive_partitioning=true)"


def _where(f: Filters) -> tuple[str, list]:
    clauses = ["operating_day BETWEEN ? AND ?", "event_type = ?"]
    params: list = [f.start, f.end, f.event_type]
    for column, values in (("product", f.products), ("operator_abbr", f.operators)):
        if values:
            clauses.append(f"{column} IN ({', '.join('?' * len(values))})")
            params.extend(values)
    if f.line_key:
        clauses.append("line_key = ?")
        params.append(f.line_key)
    return " AND ".join(clauses), params


def filter_options(con: duckdb.DuckDBPyConnection) -> dict:
    """Available date range, products and operators."""
    lo, hi = con.execute(f"SELECT min(operating_day), max(operating_day) FROM {_mart()}").fetchone()
    products = [
        r[0]
        for r in con.execute(f"SELECT DISTINCT product FROM {_mart()} ORDER BY 1").fetchall()
        if r[0]
    ]
    operators = [
        r[0]
        for r in con.execute(f"SELECT DISTINCT operator_abbr FROM {_mart()} ORDER BY 1").fetchall()
        if r[0]
    ]
    return {"min_day": lo, "max_day": hi, "products": products, "operators": operators}


def summary(con: duckdb.DuckDBPyConnection, f: Filters) -> pd.Series:
    where, params = _where(f)
    return con.execute(f"SELECT {_METRICS} FROM {_mart()} WHERE {where}", params).df().iloc[0]


def by_hour(con: duckdb.DuckDBPyConnection, f: Filters) -> pd.DataFrame:
    where, params = _where(f)
    return con.execute(
        f"SELECT hour, {_METRICS} FROM {_mart()} WHERE {where} GROUP BY hour ORDER BY hour", params
    ).df()


def by_line(con: duckdb.DuckDBPyConnection, f: Filters, min_measured: int = 30) -> pd.DataFrame:
    """Lines ranked from least to most punctual. Lines with few measurements are dropped."""
    where, params = _where(f)
    return con.execute(
        f"""
        SELECT line_key, any_value(product) AS product, {_METRICS}
        FROM {_mart()} WHERE {where}
        GROUP BY line_key
        HAVING sum(n_measured) >= ?
        ORDER BY punctuality_pct ASC, n_measured DESC
        """,
        [*params, min_measured],
    ).df()


def weekday_hour(con: duckdb.DuckDBPyConnection, f: Filters) -> pd.DataFrame:
    """Punctuality by ISO weekday (1 = Monday) and hour of day."""
    where, params = _where(f)
    return con.execute(
        f"""
        SELECT isodow(operating_day) AS weekday, hour, {_METRICS}
        FROM {_mart()} WHERE {where}
        GROUP BY weekday, hour ORDER BY weekday, hour
        """,
        params,
    ).df()
