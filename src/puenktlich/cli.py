"""Command line: fetch raw files, build staging + marts, launch the dashboard."""

from __future__ import annotations

import argparse
import datetime as dt
import subprocess
import sys
from pathlib import Path

from . import config


def _day(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a date (YYYY-MM-DD): {value}") from exc


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="puenktlich", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    fetch = sub.add_parser("fetch", help="download daily Ist-Daten files into data/raw")
    group = fetch.add_mutually_exclusive_group(required=True)
    group.add_argument("--last", type=int, metavar="N", help="the N most recent days offered")
    group.add_argument(
        "--day",
        type=_day,
        action="append",
        metavar="YYYY-MM-DD",
        help="a specific day (repeatable)",
    )

    build = sub.add_parser("build", help="transform raw CSVs into staging + mart Parquet")
    build.add_argument(
        "--csv",
        type=Path,
        action="append",
        help="CSV file to process (repeatable); default: everything in data/raw",
    )
    build.add_argument("--delimiter", default=None, help="CSV delimiter (default: auto-detect)")

    sub.add_parser("dashboard", help="open the Streamlit dashboard")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "fetch":
        import requests

        from . import ingest

        try:
            paths = ingest.fetch(days=args.day, last=args.last)
        except (requests.RequestException, RuntimeError) as exc:
            print(f"fetch failed: {exc}", file=sys.stderr)
            return 1
        for path in paths:
            print(f"ready: {path}")
        return 0

    if args.command == "build":
        from . import transform

        files = args.csv or sorted(config.raw_dir().glob("*_istdaten.csv"))
        if not files:
            print(
                f"No CSV files found in {config.raw_dir()}. Run `puenktlich fetch` first.",
                file=sys.stderr,
            )
            return 1
        for path in files:
            days = transform.build(path, args.delimiter)
            print(f"built {path.name}: {', '.join(d.isoformat() for d in days)}")
        return 0

    if args.command == "dashboard":
        app = Path(__file__).with_name("dashboard.py")
        return subprocess.call([sys.executable, "-m", "streamlit", "run", str(app)])

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
