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
    session.headers.update({"User-Agent": config.USER_AGENT, "Accept": "application/json, */*"})
    retry = Retry(total=4, backoff_factor=1.5, status_forcelist=(429, 500, 502, 503, 504))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def _strings(value) -> list[str]:
    """All text in a CKAN field, which may be a string or a dict of translations."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [v for v in value.values() if isinstance(v, str)]
    return []


def parse_resources(package: dict) -> list[Resource]:
    """Extract the daily CSV resources from a CKAN ``package_show`` response.

    The day is read from the file name (``YYYY-MM-DD_istdaten.csv``), which is how the portal
    names its daily files. Both catalogs are understood: opendata.swiss may carry the address in
    ``download_url`` and the name as a dict of translations. Other resources are ignored.
    """
    found: dict[dt.date, Resource] = {}
    for res in package["result"]["resources"]:
        urls = [u for key in ("download_url", "url", "access_url") for u in _strings(res.get(key))]
        texts = [x for key in ("download_url", "url", "access_url", "identifier", "name", "title")
                 for x in _strings(res.get(key))]  # fmt: skip
        for text in texts:
            match = _DAY_RE.search(text)
            if match and urls:
                day = dt.date.fromisoformat(match.group(1))
                found[day] = Resource(day=day, url=urls[0])
                break
    return [found[d] for d in sorted(found)]


def _describe(exc: Exception) -> str:
    """One line saying what went wrong, including a hint of what the server answered."""
    response = getattr(exc, "response", None)
    if response is None:
        return f"{type(exc).__name__}: {exc}"
    body = " ".join(response.text.split())[:160]
    return f"HTTP {response.status_code} {response.reason or ''}: {body}".strip()


def list_resources(session: requests.Session | None = None) -> list[Resource]:
    """List the daily files from the first catalog that answers with at least one of them."""
    session = session or _session()
    problems = []
    for url in config.CATALOG_URLS:
        try:
            response = session.get(url, timeout=60)
            response.raise_for_status()
            resources = parse_resources(response.json())
        except (requests.RequestException, ValueError, KeyError) as exc:
            problems.append(f"{url} -> {_describe(exc)}")
            continue
        if resources:
            return resources
        problems.append(f"{url} -> answered, but lists no daily Ist-Daten files")
    raise RuntimeError("Could not list the daily files:\n  " + "\n  ".join(problems))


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
        if not response.ok:
            raise RuntimeError(
                f"Download of {resource.day} failed: {resource.url} -> "
                f"HTTP {response.status_code} {response.reason or ''}"
            )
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
