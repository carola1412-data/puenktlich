import datetime as dt

import pytest
import requests

from puenktlich import config, ingest
from puenktlich.ingest import parse_resources

PACKAGE = {
    "result": {
        "resources": [
            {
                "name": "2026-01-24_IstDaten.csv",
                "url": "https://x.example/a/2026-01-24_istdaten.csv",
            },
            {
                "name": "2026-01-22_IstDaten.csv",
                "url": "https://x.example/b/2026-01-22_istdaten.csv",
            },
            {"name": "Data dictionary", "url": "https://x.example/c/dictionary.pdf"},
            # url without a date, but the name carries it
            {"name": "2026-01-23_IstDaten.csv", "url": "https://x.example/d/download"},
        ]
    }
}


def test_parse_resources_sorts_by_day_and_skips_non_data():
    resources = parse_resources(PACKAGE)
    assert [r.day for r in resources] == [
        dt.date(2026, 1, 22),
        dt.date(2026, 1, 23),
        dt.date(2026, 1, 24),
    ]
    assert resources[1].url == "https://x.example/d/download"


# --- the catalog may answer differently, or refuse -------------------------------------------


class FakeResponse:
    reason = "Forbidden"

    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def get(self, url, timeout=None):
        self.asked.append(url)
        return self.answers[url]


OPENDATA_SWISS_PACKAGE = {
    "result": {
        "resources": [
            {
                "title": {"de": "2026-01-24_IstDaten.csv", "en": "2026-01-24_IstDaten.csv"},
                "download_url": "https://x.example/p/2026-01-24_istdaten.csv",
                "access_url": "https://x.example/p/2026-01-24_istdaten.csv",
            },
            {"title": {"en": "Documentation"}, "download_url": "https://x.example/doc.pdf"},
        ]
    }
}


def test_parse_resources_understands_opendata_swiss_records():
    (res,) = parse_resources(OPENDATA_SWISS_PACKAGE)
    assert res.day == dt.date(2026, 1, 24)
    assert res.url == "https://x.example/p/2026-01-24_istdaten.csv"


def test_falls_back_to_the_second_catalog_when_the_first_refuses():
    first, second = config.CATALOG_URLS
    session = FakeSession(
        {
            first: FakeResponse(403, text="Access denied"),
            second: FakeResponse(200, OPENDATA_SWISS_PACKAGE),
        }
    )
    resources = ingest.list_resources(session)
    assert [r.day for r in resources] == [dt.date(2026, 1, 24)]
    assert session.asked == [first, second]


def test_error_names_every_catalog_and_what_it_answered():
    first, second = config.CATALOG_URLS
    session = FakeSession(
        {
            first: FakeResponse(403, text="Access denied"),
            second: FakeResponse(200, {"result": {"resources": []}}),
        }
    )
    with pytest.raises(RuntimeError) as err:
        ingest.list_resources(session)
    message = str(err.value)
    assert first in message and "HTTP 403" in message and "Access denied" in message
    assert second in message and "lists no daily" in message


def test_session_identifies_itself():
    assert ingest._session().headers["User-Agent"].startswith("puenktlich/")
