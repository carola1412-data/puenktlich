"""Find and download the daily Ist-Daten CSV files from opentransportdata.swiss."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import config

_DAY_RE = re.compile(r"(\d{4}-\d{2}-\d{2})_istdaten\.csv", re.IGNORECASE)


@dataclass(frozen=True)
class Resource:
    """One daily file as listed by the portal."""

    day: dt.date
    url: str


def _session() -> requests.Session:
    session = requests.Session()
    retry = Retry(total=4, backoff_factor=1.5, status_forcelist=(429, 500, 502, 503, 504))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def parse_resources(package: dict) -> list[Resource]:
    """Extract the daily CSV resources from a CKAN ``package_show`` response.

    The day is read from the file name (``YYYY-MM-DD_istdaten.csv``), which is how the
    portal names its daily files. Resources that do not match are ignored.
    """
    found: dict[dt.date, Resource] = {}
    for res in package["result"]["resources"]:
        url = res.get("url") or ""
        for candidate in (url, res.get("name") or "", res.get("title") or ""):
            match = _DAY_RE.search(candidate)
            if match:
                day = dt.date.fromisoformat(match.group(1))
                found[day] = Resource(day=day, url=url)
                break
    return [found[d] for d in sorted(found)]


def list_resources(session: requests.Session | None = None) -> list[Resource]:
    session = session or _session()
    response = session.get(config.CKAN_PACKAGE_URL, timeout=60)
    response.raise_for_status()
    return parse_resources(response.json())


def raw_path(day: dt.date) -> Path:
    return config.raw_dir() / f"{day.isoformat()}_istdaten.csv"


def download(resource: Resource, session: requests.Session | None = None) -> Path:
    """Download one day, streaming to disk. Skips days that are already present."""
    dest = raw_path(resource.day)
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_suffix(".csv.part")
    session = session or _session()
    with session.get(resource.url, stream=True, timeout=120) as response:
        response.raise_for_status()
        with partial.open("wb") as fh:
            for chunk in response.iter_content(chunk_size=1 << 20):
                fh.write(chunk)
    partial.replace(dest)  # atomic: a half-downloaded file never looks complete
    return dest


def fetch(days: Iterable[dt.date] | None = None, last: int | None = None) -> list[Path]:
    """Download specific days, or the most recent ``last`` days the portal offers."""
    session = _session()
    available = {r.day: r for r in list_resources(session)}
    if not available:
        raise RuntimeError("The portal listed no daily Ist-Daten files.")

    if days is not None:
        wanted = sorted(set(days))
    elif last is not None:
        wanted = sorted(available)[-last:]
    else:
        raise ValueError("Pass either days or last.")

    missing = [d for d in wanted if d not in available]
    if missing:
        lo, hi = min(available), max(available)
        raise RuntimeError(
            f"Not offered by the portal: {', '.join(d.isoformat() for d in missing)}. "
            f"Available range: {lo} to {hi}. For older days, download the file manually from "
            "the actual-data archive and pass it with `puenktlich build --csv`."
        )
    return [download(available[d], session) for d in wanted]
