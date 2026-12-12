import duckdb
import pytest

from puenktlich import config, transform

from .conftest import SAMPLE_DAY


def staging(con):
    pattern = str(config.staging_dir() / "*" / "*.parquet")
    return con.execute(f"SELECT * FROM read_parquet('{pattern}', hive_partitioning=true)").df()


def mart(con):
    pattern = str(config.mart_dir() / "*" / "*.parquet")
    return con.execute(f"SELECT * FROM read_parquet('{pattern}', hive_partitioning=true)").df()


def test_build_returns_the_operating_day(data_dir, sample_csv):
    assert transform.build(sample_csv) == [SAMPLE_DAY]


def test_staging_events_and_delays(data_dir, sample_csv):
    transform.build(sample_csv)
    df = staging(duckdb.connect())

    # Pass-through stop (Bellevue) is excluded; empty scheduled times produce no event.
    assert "Bellevue" not in set(df.stop_name)
    # IC1: 4 + 2 + 1 events, S3: 2, tram 11: 3 (Bellevue excluded) -> 12
    assert len(df) == 12

    def delay(journey, stop, kind):
        row = df[(df.journey_id == journey) & (df.stop_name == stop) & (df.event_type == kind)]
        assert len(row) == 1
        return row.iloc[0].delay_s

    assert delay("85:11:1:001", "Zürich HB", "departure") == 30
    assert delay("85:11:1:001", "Olten", "arrival") == 60
    assert delay("85:11:1:001", "Olten", "departure") == 250
    assert delay("85:11:1:001", "Bern", "arrival") == 560
    assert delay("85:11:1:002", "Bern", "arrival") == -30  # early is kept raw in staging
    # German status GESCHAETZT is accepted as an actual time
    assert delay("85:3849:11:001", "Central", "arrival") == 285


def test_forecasts_and_cancellations_are_not_measured(data_dir, sample_csv):
    transform.build(sample_csv)
    df = staging(duckdb.connect())

    forecast = df[df.stop_name == "Stadelhofen"].iloc[0]
    assert not forecast.is_measured and forecast.status == "FORECAST"

    cancelled = df[df.is_cancelled]
    assert len(cancelled) == 2
    assert not cancelled.is_measured.any()
    assert cancelled.delay_s.isna().all()


def test_additional_trip_flag(data_dir, sample_csv):
    transform.build(sample_csv)
    df = staging(duckdb.connect())
    assert df[df.is_additional].journey_id.tolist() == ["85:11:1:003"]


def test_mart_counts(data_dir, sample_csv):
    transform.build(sample_csv)
    df = mart(duckdb.connect())

    def row(line, kind, hour):
        r = df[(df.line_key == line) & (df.event_type == kind) & (df.hour == hour)]
        assert len(r) == 1
        return r.iloc[0]

    # IC1 arrivals 08:xx: 60 s (on time) and 560 s (late)
    r = row("SBB IC1", "arrival", 8)
    assert (r.n_events, r.n_measured, r.n_on_time, r.n_late) == (2, 2, 1, 1)
    assert (r.sum_delay_s, r.max_delay_s) == (620, 560)

    # IC1 arrivals 17:xx: -30 s (early, counted as 0 in the sum) and 185 s (just over 3 min)
    r = row("SBB IC1", "arrival", 17)
    assert (r.n_measured, r.n_on_time, r.n_late, r.sum_delay_s) == (2, 1, 0, 185)

    # IC1 departures 08:xx: 30 s and 250 s
    r = row("SBB IC1", "departure", 8)
    assert (r.n_measured, r.n_on_time, r.sum_delay_s) == (2, 1, 280)

    # Tram 11 arrivals 07:xx: one measured (285 s), one forecast only
    r = row("VBZ 11", "arrival", 7)
    assert (r.n_events, r.n_measured, r.n_on_time, r.sum_delay_s) == (2, 1, 0, 285)

    # S3 is cancelled: events counted, nothing measured
    r = row("SBB S3", "departure", 9)
    assert (r.n_events, r.n_cancelled, r.n_measured) == (1, 1, 0)


def test_rebuild_is_idempotent(data_dir, sample_csv):
    transform.build(sample_csv)
    first = (
        mart(duckdb.connect())
        .sort_values(["line_key", "event_type", "hour"])
        .reset_index(drop=True)
    )
    transform.build(sample_csv)
    second = (
        mart(duckdb.connect())
        .sort_values(["line_key", "event_type", "hour"])
        .reset_index(drop=True)
    )
    assert first.equals(second)


def test_missing_columns_fail_clearly(data_dir, tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("A;B\n1;2\n")
    with pytest.raises(ValueError, match="missing expected columns"):
        transform.build(bad)


def test_product_names_are_normalised(data_dir, sample_csv, tmp_path):
    shouted = tmp_path / "shouted.csv"
    shouted.write_text(sample_csv.read_text(encoding="utf-8").replace(";Tram;", ";TRAM;"), "utf-8")
    transform.build(shouted)
    df = staging(duckdb.connect())
    assert set(df["product"]) == {"Tram", "Zug"}
