"""Command line: fetch, build, update, export the static site data, launch the dashboard."""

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

    update = sub.add_parser(
        "update", help="keep the mart for the last N days, one day at a time (used by CI)"
    )
    update.add_argument("--days", type=int, default=30, help="window length in days (default 30)")
    update.add_argument(
        "--max-new",
        type=int,
        default=None,
        help="process at most N new days per run (newest first)",
    )

    export = sub.add_parser("export", help="write the JSON file for the static site")
    export.add_argument("--out", type=Path, default=Path("site/data"), help="output folder")
    export.add_argument("--days", type=int, default=30, help="window length in days (default 30)")
    export.add_argument(
        "--demo", action="store_true", help="mark the data as synthetic demo data in the output"
    )

    demo = sub.add_parser(
        "demo", help="build the site data from synthetic demo data (uses ./data-demo)"
    )
    demo.add_argument("--out", type=Path, default=Path("site/data"), help="output folder")
    demo.add_argument("--days", type=int, default=30)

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

    if args.command == "update":
        import requests

        from . import pipeline

        try:
            done = pipeline.update(args.days, args.max_new)
        except (requests.RequestException, RuntimeError) as exc:
            print(f"update failed: {exc}", file=sys.stderr)
            return 1
        print(f"processed {len(done)} new day(s): {', '.join(d.isoformat() for d in done) or '-'}")
        return 0

    if args.command == "export":
        from . import export

        try:
            path = export.export(args.out, days=args.days, demo=args.demo)
        except RuntimeError as exc:
            print(f"export failed: {exc}", file=sys.stderr)
            return 1
        print(f"wrote {path} ({path.stat().st_size / 1024:.0f} KB)")
        return 0

    if args.command == "demo":
        import os

        os.environ["PUENKTLICH_DATA_DIR"] = "data-demo"  # never touch real data
        from . import demo

        path = demo.build_demo(args.out, days=args.days)
        print(f"wrote {path} ({path.stat().st_size / 1024:.0f} KB), synthetic demo data")
        return 0

    if args.command == "dashboard":
        app = Path(__file__).with_name("dashboard.py")
        return subprocess.call([sys.executable, "-m", "streamlit", "run", str(app)])

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
