"""Paths and metric definitions. Everything tunable lives here."""

from __future__ import annotations

import os
from pathlib import Path

# --- Source ------------------------------------------------------------------------------
# Catalog APIs (CKAN) that list the daily "Ist-Daten" (actual data) files, tried in order.
# The first is the portal that hosts the files; the second is the opendata.swiss catalog, which
# lists the same files. Version 1 of the dataset was discontinued on 30 June 2026; v2 is live.
CATALOG_URLS = (
    "https://data.opentransportdata.swiss/api/3/action/package_show?id=ist-daten-v2",
    "https://ckan.opendata.swiss/api/3/action/package_show?id=ist-daten-v2",
)
# Identify ourselves, as public APIs expect, instead of the default script user agent.
USER_AGENT = "puenktlich/0.1 (+https://github.com/carola1412-data/puenktlich)"

# --- Metric definitions ------------------------------------------------------------------
# A stop event counts as "on time" when its delay is strictly below this many seconds.
# 3 minutes is the usual Swiss convention for rail punctuality; change it here if needed.
ON_TIME_THRESHOLD_S = 180
# A stop event counts as "late" (significantly delayed) at or above this many seconds.
LATE_THRESHOLD_S = 360

# Forecast-status values that mean "a real or estimated actual time is available".
# The portal documents ESTIMATED/REAL; older files used the German names GESCHAETZT/REAL.
# FORECAST and UNKNOWN are predictions without a measurement and are not used for delays.
ACTUAL_STATUSES = ("REAL", "ESTIMATED")
# German -> English status names, so both generations of files are handled.
STATUS_ALIASES = {
    "UNBEKANNT": "UNKNOWN",
    "PROGNOSE": "FORECAST",
    "GESCHAETZT": "ESTIMATED",
}


# --- Paths (resolved at call time so tests / users can override with an env var) ---------
def data_dir() -> Path:
    return Path(os.environ.get("PUENKTLICH_DATA_DIR", "data"))


def raw_dir() -> Path:
    return data_dir() / "raw"


def staging_dir() -> Path:
    return data_dir() / "staging" / "stop_events"


def mart_dir() -> Path:
    return data_dir() / "marts" / "delays_by_line_hour"
