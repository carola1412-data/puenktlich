import datetime as dt

from puenktlich import config, ingest, pipeline

from .conftest import FIXTURE

DAYS = [dt.date(2026, 1, 22), dt.date(2026, 1, 23), dt.date(2026, 1, 24)]


def fake_portal(monkeypatch):
    """Pretend the portal offers DAYS; 'downloading' writes the fixture re-dated to that day."""
    calls = []
    original = FIXTURE.read_text(encoding="utf-8")

    def list_resources(session=None):
        return [ingest.Resource(day=d, url=f"https://example.invalid/{d}") for d in DAYS]

    def download(resource, session=None):
        calls.append(resource.day)
        dest = ingest.raw_path(resource.day)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(
            original.replace("24.01.2026", f"{resource.day:%d.%m.%Y}"), encoding="utf-8"
        )
        return dest

    monkeypatch.setattr(ingest, "list_resources", list_resources)
    monkeypatch.setattr(ingest, "download", download)
    return calls


def mart_days():
    return sorted(
        dt.date.fromisoformat(p.name.split("=")[1])
        for p in config.mart_dir().glob("operating_day=*")
    )


def test_update_keeps_only_the_window_and_cleans_up(data_dir, monkeypatch):
    calls = fake_portal(monkeypatch)

    done = pipeline.update(days=2)

    assert done == DAYS[1:]
    assert sorted(calls) == DAYS[1:]  # the oldest day is outside the window, never downloaded
    assert mart_days() == DAYS[1:]
    assert not list(config.raw_dir().glob("*.csv"))  # big files do not pile up
    assert not list(config.staging_dir().glob("operating_day=*"))  # nor does staging


def test_update_skips_days_already_in_the_mart(data_dir, monkeypatch):
    calls = fake_portal(monkeypatch)
    pipeline.update(days=2)
    calls.clear()

    assert pipeline.update(days=2) == []
    assert calls == []


def test_update_downloads_only_the_new_day_and_prunes_the_oldest(data_dir, monkeypatch):
    calls = fake_portal(monkeypatch)
    pipeline.update(days=2)  # window: 23, 24

    # the portal moves on by one day: now offers 23, 24, 25
    new_day = dt.date(2026, 1, 25)
    original = FIXTURE.read_text(encoding="utf-8")
    monkeypatch.setattr(
        ingest,
        "list_resources",
        lambda session=None: [ingest.Resource(day=d, url="x") for d in [*DAYS[1:], new_day]],
    )
    calls.clear()

    def download(resource, session=None):
        calls.append(resource.day)
        dest = ingest.raw_path(resource.day)
        dest.write_text(
            original.replace("24.01.2026", f"{resource.day:%d.%m.%Y}"), encoding="utf-8"
        )
        return dest

    monkeypatch.setattr(ingest, "download", download)

    assert pipeline.update(days=2) == [new_day]
    assert calls == [new_day]
    assert mart_days() == [DAYS[2], new_day]  # 23 January fell out of the window


def test_prune_removes_only_older_days(data_dir, monkeypatch):
    fake_portal(monkeypatch)
    pipeline.update(days=3)
    assert pipeline.prune(dt.date(2026, 1, 24)) == DAYS[:2]
    assert mart_days() == [DAYS[2]]


def test_max_new_processes_the_newest_days_first(data_dir, monkeypatch):
    calls = fake_portal(monkeypatch)

    assert pipeline.update(days=3, max_new=1) == [DAYS[2]]
    assert calls == [DAYS[2]]

    # the next run continues backwards from where the last one stopped
    calls.clear()
    assert pipeline.update(days=3, max_new=1) == [DAYS[1]]
    assert mart_days() == DAYS[1:]
