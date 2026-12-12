"""Rolling-window update: keep the mart for the last N operating days, nothing more.

Designed for a CI runner with a small disk: days are processed one at a time, and the
big raw CSV and the staging Parquet of a day are deleted as soon as its mart exists.
Only the mart (a few MB per day) is kept between runs.
"""

from __future__ import annotations

import datetime as dt
import shutil

from . import config, ingest, transform


def _partition(root, day: dt.date):
    return root / f"operating_day={day.isoformat()}"


def have_mart(day: dt.date) -> bool:
    return any(_partition(config.mart_dir(), day).glob("*.parquet"))


def prune(keep_from: dt.date) -> list[dt.date]:
    """Delete mart partitions older than ``keep_from``. Returns the days removed."""
    removed = []
    root = config.mart_dir()
    for part in sorted(root.glob("operating_day=*")):
        day = dt.date.fromisoformat(part.name.split("=", 1)[1])
        if day < keep_from:
            shutil.rmtree(part)
            removed.append(day)
    return removed


def update(days: int = 30, max_new: int | None = None) -> list[dt.date]:
    """Make sure the mart covers the last ``days`` days the portal offers.

    Days already in the mart are skipped, so a daily run only downloads the new day.
    ``max_new`` caps how many days are processed in one run (newest first), so a first run on
    an empty mart fills the window over several runs instead of one very long one.
    Returns the days that were processed in this run.
    """
    if days < 1:
        raise ValueError("days must be at least 1")

    session = ingest._session()
    window = ingest.list_resources(session)[-days:]
    if not window:
        raise RuntimeError("The portal listed no daily Ist-Daten files.")

    done = []
    for resource in reversed(window):  # newest first
        if have_mart(resource.day):
            continue
        if max_new is not None and len(done) >= max_new:
            break
        csv_path = ingest.download(resource, session)
        try:
            transform.build(csv_path)
        finally:
            csv_path.unlink(missing_ok=True)
            shutil.rmtree(_partition(config.staging_dir(), resource.day), ignore_errors=True)
        done.append(resource.day)

    prune(window[0].day)
    return sorted(done)
