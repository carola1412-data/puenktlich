"""Smoke test: the Streamlit app renders on real pipeline output without raising."""

from pathlib import Path

import puenktlich
from puenktlich import transform

APP = Path(puenktlich.__file__).with_name("dashboard.py")


def test_dashboard_renders_with_data(data_dir, sample_csv):
    from streamlit.testing.v1 import AppTest

    transform.build(sample_csv)
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception, at.exception
    assert [m.label for m in at.metric] == ["On time", "Mean delay", "Late", "Cancelled stops"]


def test_dashboard_explains_missing_data(data_dir):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception, at.exception
    assert any("No data found" in w.value for w in at.warning)
