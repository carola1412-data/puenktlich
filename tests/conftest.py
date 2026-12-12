import datetime as dt
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "sample_istdaten.csv"
SAMPLE_DAY = dt.date(2026, 1, 24)


@pytest.fixture
def sample_csv() -> Path:
    return FIXTURE


@pytest.fixture
def data_dir(tmp_path, monkeypatch) -> Path:
    """Isolated data directory so tests never touch real data."""
    monkeypatch.setenv("PUENKTLICH_DATA_DIR", str(tmp_path))
    return tmp_path
