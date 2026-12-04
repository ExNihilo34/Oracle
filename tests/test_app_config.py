"""Tests for oracle/config.py: reading config.json safely, value limits, the data folder."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from oracle import config
from oracle.config import MAX_IDLE_UNLOAD_MINUTES, ConfigStore, normalize


def _write(path: Path, cfg: dict) -> None:
    path.write_text(json.dumps(cfg), encoding="utf-8")


def _flaky_reads(monkeypatch: pytest.MonkeyPatch, target: Path, failures: int) -> list[int]:
    """config.json can't be read ``failures`` times (another program has it open)."""
    real = Path.read_text
    count = [0]

    def read_text(self: Path, *a, **kw):  # type: ignore[no-untyped-def]
        if self == target and count[0] < failures:
            count[0] += 1
            raise PermissionError(13, "The process cannot access the file")
        return real(self, *a, **kw)

    monkeypatch.setattr(Path, "read_text", read_text)
    return count


@pytest.fixture(autouse=True)
def _fast_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ConfigStore, "READ_RETRY_SECONDS", 0.0)


def test_a_briefly_locked_config_is_read_after_retrying(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "config.json"
    _write(path, {"settings": {"userName": "Jo", "digitalRain": False}, "lastModelId": "m1"})
    _flaky_reads(monkeypatch, path, 3)
    store = ConfigStore(path)
    assert not store.unreadable
    cfg = store.get()
    assert cfg["settings"]["userName"] == "Jo" and cfg["lastModelId"] == "m1"


def test_an_unreadable_config_is_never_replaced_by_defaults(tmp_path: Path,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "config.json"
    _write(path, {"settings": {"userName": "Jo"}, "lastModelId": "m1"})
    before = path.read_bytes()
    count = _flaky_reads(monkeypatch, path, 10 ** 6)
    store = ConfigStore(path)
    assert store.unreadable and store.get()["settings"]["userName"] == ""
    store.update(lambda c: c.__setitem__("lastModelId", "other"))
    assert path.read_bytes() == before  # the user's settings are still on disk
    assert not list(tmp_path.glob("config.json.broken-*"))
    # The file can be read again: the next change starts from it, not from the defaults.
    count[0] = 10 ** 6  # no more failures
    cfg = store.update(lambda c: c["settings"].__setitem__("digitalRain", False))
    assert not store.unreadable
    assert cfg["settings"]["userName"] == "Jo" and cfg["lastModelId"] == "m1"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["settings"]["userName"] == "Jo" and on_disk["settings"]["digitalRain"] is False


def test_a_damaged_config_is_set_aside(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    store = ConfigStore(path)
    assert not store.unreadable and store.get()["settings"]["userName"] == ""
    assert len(list(tmp_path.glob("config.json.broken-*"))) == 1


@pytest.mark.parametrize("value, expected", [
    (10 ** 12, MAX_IDLE_UNLOAD_MINUTES), (-5, 0), (30, 30), (12.7, 12), (math.inf, 0), (math.nan, 0),
    ("30", 0), (True, 0),
])
def test_idle_unload_minutes_is_kept_in_range(value: object, expected: int) -> None:
    assert normalize({"settings": {"idleUnloadMinutes": value}})["settings"]["idleUnloadMinutes"] == expected


def test_downloaded_list_is_cleaned() -> None:
    assert normalize({"downloaded": ["a/b:Q4", "a/b:Q4", 3, "", "c/d:Q8"]})["downloaded"] == ["a/b:Q4", "c/d:Q8"]
    assert normalize({"downloaded": "a/b:Q4"})["downloaded"] == []


def test_new_data_folder_variable_wins_over_the_old_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(config.ENV_HOME, str(tmp_path / "new"))
    monkeypatch.setenv(config.LEGACY_ENV_HOME, str(tmp_path / "old"))
    assert config.Paths.default().data_dir == tmp_path / "new"
    monkeypatch.delenv(config.ENV_HOME)
    assert config.Paths.default().data_dir == tmp_path / "old"  # not created yet: still honoured
