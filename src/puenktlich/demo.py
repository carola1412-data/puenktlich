"""Synthetic demo data, so the site can be built and previewed without the real feed.

Everything here is invented: fictional operator ("DEMO"), fictional lines, random delays. It is
written in the same CSV format as the real Ist-Daten and goes through the real pipeline
(CSV -> staging -> mart -> JSON), which makes it a useful end-to-end check. The site marks it as
demo data. It says nothing about the real network.
"""

from __future__ import annotations

import csv
import datetime as dt
import random
from pathlib import Path

from . import config, export, transform

HEADER = [
    "BETRIEBSTAG", "FAHRT_BEZEICHNER", "BETREIBER_ID", "BETREIBER_ABK", "BETREIBER_NAME",
    "PRODUKT_ID", "LINIEN_ID", "LINIEN_TEXT", "UMLAUF_ID", "VERKEHRSMITTEL_TEXT",
    "ZUSATZFAHRT_TF", "FAELLT_AUS_TF", "BPUIC", "HALTESTELLEN_NAME", "ANKUNFTSZEIT",
    "AN_PROGNOSE", "AN_PROGNOSE_STATUS", "ABFAHRTSZEIT", "AB_PROGNOSE", "AB_PROGNOSE_STATUS",
    "DURCHFAHRT_TF", "SLOID",
]  # fmt: skip

# (product, label prefix, how many lines, base chance a stop is on time)
PRODUCTS = [
    ("Zug", "R", 14, 0.90),
    ("Bus", "B", 16, 0.84),
    ("Tram", "T", 8, 0.88),
    ("Metro", "M", 2, 0.95),
    ("Schiff", "S", 3, 0.93),
]
STOPS_PER_JOURNEY = 6
JOURNEYS_PER_HOUR = 2


def _fmt(ts: dt.datetime, seconds: bool = False) -> str:
    return ts.strftime("%d.%m.%Y %H:%M:%S" if seconds else "%d.%m.%Y %H:%M")


def _rows_for_day(day: dt.date, rng: random.Random, lines: list[tuple]) -> list[list[str]]:
    weekend = day.weekday() >= 5
    rows = []
    for product, label, quality in lines:
        for hour in range(5, 24):
            rush = hour in (7, 8, 16, 17, 18)
            p_on_time = quality - (0.07 if rush and not weekend else 0) + (0.03 if weekend else 0)
            for j in range(JOURNEYS_PER_HOUR):
                journey = f"DEMO:{label}:{day:%Y%m%d}:{hour:02d}{j}"
                start = dt.datetime.combine(day, dt.time(hour, j * 30))
                cancelled = rng.random() < 0.012
                late_by = 0.0 if rng.random() < p_on_time else 180 + rng.expovariate(1 / 240)
                for stop in range(STOPS_PER_JOURNEY):
                    scheduled = start + dt.timedelta(minutes=4 * stop)
                    delay = late_by * rng.uniform(0.8, 1.2) if late_by else rng.uniform(-30, 150)
                    actual = scheduled + dt.timedelta(seconds=round(delay))
                    first, last = stop == 0, stop == STOPS_PER_JOURNEY - 1
                    forecast_only = cancelled or rng.random() < 0.02
                    status = "PROGNOSE" if forecast_only else "REAL"
                    actual_s = "" if cancelled else _fmt(actual, True)
                    arr = ("", "", "") if first else (_fmt(scheduled), actual_s, status)
                    dep = ("", "", "") if last else (_fmt(scheduled), actual_s, status)
                    rows.append([
                        f"{day:%d.%m.%Y}", journey, "DEMO:1", "DEMO", "Demo operator",
                        product, f"DEMO:{label}", label, "", product, "false",
                        "true" if cancelled else "false", str(8_000_000 + stop),
                        f"Demo stop {stop + 1}", *arr, *dep, "false", "",
                    ])  # fmt: skip
    return rows


def generate_csv(day: dt.date, path: Path, seed: int = 7) -> Path:
    """Write one synthetic daily file in the Ist-Daten format."""
    rng = random.Random(f"{seed}-{day.isoformat()}")
    line_rng = random.Random(seed)  # line quality is stable across days
    lines = []
    for product, prefix, count, base in PRODUCTS:
        for i in range(1, count + 1):
            lines.append(
                (product, f"{prefix}{i}", min(0.985, max(0.55, line_rng.gauss(base, 0.05))))
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerow(HEADER)
        writer.writerows(_rows_for_day(day, rng, lines))
    return path


def build_demo(out_dir: Path, days: int = 30, end: dt.date | None = None) -> Path:
    """Generate ``days`` synthetic days, run them through the pipeline and export the JSON."""
    end = end or dt.date.today() - dt.timedelta(days=1)
    for offset in range(days - 1, -1, -1):
        day = end - dt.timedelta(days=offset)
        csv_path = generate_csv(day, config.raw_dir() / f"{day.isoformat()}_istdaten.csv")
        try:
            transform.build(csv_path)
        finally:
            csv_path.unlink(missing_ok=True)
    return export.export(out_dir, days=days, demo=True, min_line_measured=20)
