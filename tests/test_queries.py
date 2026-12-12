import pytest

from puenktlich import queries, transform

from .conftest import SAMPLE_DAY


@pytest.fixture
def con(data_dir, sample_csv):
    transform.build(sample_csv)
    return queries.connect()


def flt(**kw):
    return queries.Filters(start=SAMPLE_DAY, end=SAMPLE_DAY, **kw)


def test_has_data(data_dir, sample_csv):
    assert not queries.has_data()
    transform.build(sample_csv)
    assert queries.has_data()


def test_filter_options(con):
    opts = queries.filter_options(con)
    assert opts["min_day"] == opts["max_day"] == SAMPLE_DAY
    assert opts["products"] == ["Tram", "Zug"]
    assert opts["operators"] == ["SBB", "VBZ"]


def test_summary_is_computed_from_counts(con):
    s = queries.summary(con, flt(event_type="arrival"))
    # arrivals measured: IC1 60, 560, -30, 185 and tram 285 -> on time: 60 and -30 = 2 of 5
    assert s.n_measured == 5
    assert s.punctuality_pct == pytest.approx(40.0)
    assert s.late_pct == pytest.approx(20.0)  # only 560 s
    assert s.mean_delay_min == pytest.approx((60 + 560 + 0 + 185 + 285) / 5 / 60)


def test_filters_by_product_and_line(con):
    trams = queries.summary(con, flt(products=("Tram",)))
    assert trams.n_measured == 1

    hours = queries.by_hour(con, flt(line_key="SBB IC1"))
    assert hours.hour.tolist() == [8, 17]


def test_by_line_min_measured_and_order(con):
    lines = queries.by_line(con, flt(), min_measured=1)
    assert set(lines.line_key) == {"SBB IC1", "VBZ 11"}  # S3 has no measurement at all
    assert lines.punctuality_pct.is_monotonic_increasing
    assert queries.by_line(con, flt(), min_measured=100).empty


def test_weekday_hour_uses_iso_weekday(con):
    grid = queries.weekday_hour(con, flt())
    assert set(grid.weekday) == {6}  # 24 Jan 2026 is a Saturday
