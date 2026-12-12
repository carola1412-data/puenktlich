import datetime as dt
import json

import pytest

from puenktlich import demo, export, transform


@pytest.fixture
def built(data_dir, sample_csv):
    transform.build(sample_csv)


def table(payload, name):
    cols = payload[name]["cols"]
    return [dict(zip(cols, row, strict=True)) for row in payload[name]["rows"]]


def test_hourly_matches_the_mart(built):
    payload = export.build_payload(days=30)
    hourly = table(payload, "hourly")

    ic1_8 = next(
        r for r in hourly if r["product"] == "Zug" and r["event"] == "arrival" and r["hour"] == 8
    )
    assert (ic1_8["day"], ic1_8["measured"], ic1_8["on_time"], ic1_8["late"]) == (
        "2026-01-24",
        2,
        1,
        1,
    )
    assert ic1_8["delay_s"] == 620


def test_window_is_anchored_on_the_latest_day(built):
    meta = export.build_payload(days=7)["meta"]
    assert meta["window_end"] == "2026-01-24"
    assert meta["window_start"] == "2026-01-18"
    assert meta["days_present"] == 1
    assert (meta["on_time_minutes"], meta["late_minutes"]) == (3, 6)
    assert meta["demo"] is False


def test_lines_below_the_minimum_are_dropped(built):
    assert table(export.build_payload(), "lines") == []  # sample lines have < 20 measurements
    lines = table(export.build_payload(min_line_measured=1), "lines")
    assert {r["line"] for r in lines} == {"SBB IC1", "VBZ 11"}


def test_line_hours_cover_the_busiest_lines(built):
    rows = table(export.build_payload(top_lines=1), "line_hours")
    assert {r["line"] for r in rows if r["event"] == "arrival"} == {"SBB IC1"}  # 4 vs 1 measured


def test_export_writes_valid_json(built, tmp_path):
    path = export.export(tmp_path / "site" / "data", days=30, demo=True)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert path.name == "dashboard.json"
    assert data["meta"]["demo"] is True
    assert set(data) == {"meta", "hourly", "lines", "line_hours"}


def test_export_fails_clearly_without_data(data_dir):
    with pytest.raises(RuntimeError, match="No mart data"):
        export.build_payload()


def test_demo_is_deterministic_and_marked_synthetic(data_dir, tmp_path):
    end = dt.date(2026, 3, 2)
    first = demo.build_demo(tmp_path / "a", days=2, end=end)
    second = demo.build_demo(tmp_path / "b", days=2, end=end)

    a, b = (json.loads(p.read_text(encoding="utf-8")) for p in (first, second))
    for payload in (a, b):
        payload["meta"].pop("generated_at")
    assert a == b
    assert a["meta"]["demo"] is True
    assert a["meta"]["days_present"] == 2
    assert a["lines"]["rows"], "demo lines should clear the minimum-measurements filter"
    assert all(row[0].startswith("DEMO") for row in a["lines"]["rows"])


def test_spellings_of_a_transport_type_are_merged_even_in_older_marts(data_dir):
    """The feed spells 'Bus' and 'BUS'. Marts built before the fix may hold both."""
    from puenktlich import config

    part = config.mart_dir() / "operating_day=2026-01-24"
    part.mkdir(parents=True)
    import duckdb

    duckdb.connect().execute(
        f"""
        COPY (SELECT * FROM (VALUES
            ('BUS', 'X', 'X 1', 'arrival', 8, 10, 0, 10, 8, 1, 600, 900),
            ('Bus', 'X', 'X 1', 'arrival', 8, 20, 1, 19, 15, 2, 1200, 1500)
        ) AS t(product, operator_abbr, line_key, event_type, hour, n_events, n_cancelled,
               n_measured, n_on_time, n_late, sum_delay_s, max_delay_s))
        TO '{part}/data_0.parquet' (FORMAT parquet)
        """
    )
    payload = export.build_payload(min_line_measured=1)
    hourly = table(payload, "hourly")
    assert [(r["product"], r["measured"], r["on_time"]) for r in hourly] == [("Bus", 29, 23)]
    assert [r["product"] for r in table(payload, "lines")] == ["Bus"]
