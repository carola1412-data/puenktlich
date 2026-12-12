import datetime as dt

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
