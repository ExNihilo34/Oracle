"""Tests for oracle/config.py: reading config.json safely, value limits, the data folder."""

from __future__ import annotations

import json
import math
import os
import sys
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


def test_refresh_switches_to_the_file_once_it_can_be_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                          caplog: pytest.LogCaptureFixture) -> None:
    path = tmp_path / "config.json"
    _write(path, {"settings": {"userName": "Jo", "requireLoginOnPC": True}})
    count = _flaky_reads(monkeypatch, path, 10 ** 6)
    with caplog.at_level("INFO", logger="oracle.config"):
        store = ConfigStore(path)
        reads = count[0]
        for _ in range(3):
            assert store.refresh() is False  # still locked: one quick try each time, no waiting
        assert count[0] == reads + 3
        assert store.get()["settings"]["requireLoginOnPC"] is False  # the stand-in defaults
        count[0] = 10 ** 6  # the other program lets go of the file
        assert store.refresh() is True
    assert not store.unreadable
    s = store.get()["settings"]
    assert s["userName"] == "Jo" and s["requireLoginOnPC"] is True
    # Logged once when it couldn't be read and once when it could again, not at every try.
    assert [r.levelname for r in caplog.records] == ["ERROR", "INFO"]
    path.unlink()
    assert store.refresh() is True and store.get()["settings"]["userName"] == "Jo"  # read: not read again


def test_a_config_that_disappears_while_it_couldnt_be_read_is_started_afresh(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "config.json"
    _write(path, {"settings": {"userName": "Jo"}})
    count = _flaky_reads(monkeypatch, path, 10 ** 6)
    store = ConfigStore(path)
    assert store.unreadable
    path.unlink()
    count[0] = 10 ** 6
    assert store.refresh() is True  # no file is not an unreadable file: changes are saved again
    store.update(lambda c: c["settings"].__setitem__("userName", "Sam"))
    assert json.loads(path.read_text(encoding="utf-8"))["settings"]["userName"] == "Sam"


def test_folders_saved_with_variables_by_an_older_oracle_are_still_scanned(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Oracle 1.0 stored folders as typed and filled in the variables at every scan; the scan now
    uses stored folders as they are, so they are filled in once, when config.json is read."""
    from oracle import models
    from tests.test_models import mk

    mk(tmp_path / "Somewhere" / "Models" / "tiny.gguf")
    monkeypatch.setenv("ORACLE_TEST_SOMEWHERE", str(tmp_path / "Somewhere"))
    monkeypatch.setenv("HOME", str(tmp_path / "Somewhere"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "Somewhere"))
    var = "%ORACLE_TEST_SOMEWHERE%" if sys.platform == "win32" else "$ORACLE_TEST_SOMEWHERE"
    full = str(tmp_path / "Somewhere" / "Models")
    sep = os.sep
    path = tmp_path / "config.json"
    _write(path, {"settings": {"modelFolders": [f"{var}{sep}Models", "${ORACLE_TEST_SOMEWHERE}" + f"{sep}Models",
                                                f"~{sep}Models", full, "D:\\AI", "$NOT_A_VARIABLE_ANYWHERE/x"]}})
    store = ConfigStore(path)
    folders = store.get()["settings"]["modelFolders"]
    # Filled in (the same folder listed several ways is kept once); anything else is left as it is.
    assert folders == [full, "D:\\AI", "$NOT_A_VARIABLE_ANYWHERE/x"]
    assert json.loads(path.read_text(encoding="utf-8"))["settings"]["modelFolders"] == folders  # saved
    found = models.scan_sync(folders, [])
    assert [m.path for m in found] == [str(tmp_path / "Somewhere" / "Models" / "tiny.gguf")]
    # Changes made later (adding folders checks and fills them in itself) are kept as they are.
    store.update(lambda c: c["settings"].__setitem__("modelFolders", [f"{var}{sep}Other"]))
    assert store.get()["settings"]["modelFolders"] == [f"{var}{sep}Other"]


def test_a_damaged_config_is_set_aside(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    store = ConfigStore(path)
    assert not store.unreadable and store.get()["settings"]["userName"] == ""
    assert len(list(tmp_path.glob("config.json.broken-*"))) == 1


@pytest.mark.parametrize("raw", [
    {"settings": None}, {"settings": []}, {"settings": "dark"}, {"engine": None}, {"engine": "b9000"},
    {"engine": ["b9000"]}, {"models": {"m": 5, "n": "default", "ok": {"topK": 40}}}, {"models": []},
    {"engine": {"lastUpdateCheck": "2026-01-01T00:00:00Z", "latest": 9000, "tag": None, "note": ["x"]}},
    {"engine": {"lastUpdateCheck": True}}, {"engine": {"lastUpdateCheck": float("nan")}},
    {"lastModelId": 7, "downloaded": {"a": 1}, "port": "8484", "installedVersion": 1, "version": "one"},
])
def test_a_config_with_values_of_the_wrong_kind_still_opens(tmp_path: Path, raw: dict) -> None:
    """A hand-edited file that is valid JSON but holds the wrong kind of value somewhere must not
    stop Oracle from starting: such a value is replaced by its default, the rest is kept."""
    path = tmp_path / "config.json"
    _write(path, {**raw, "classicPort": 9001})
    store = ConfigStore(path)
    cfg = store.get()
    defaults = config.default_config()
    assert not store.unreadable and cfg["classicPort"] == 9001
    assert not list(tmp_path.glob("config.json.broken-*"))  # nothing was damaged: the file stays
    assert isinstance(cfg["settings"], dict) and set(cfg["settings"]) >= set(defaults["settings"])
    assert isinstance(cfg["lastModelId"], str) and isinstance(cfg["downloaded"], list)
    assert isinstance(cfg["installedVersion"], str) and isinstance(cfg["version"], int)
    assert all(isinstance(v, dict) for v in cfg["models"].values())
    if isinstance(raw.get("models"), dict):
        assert cfg["models"] == {"ok": {"topK": 40}}
    engine = cfg["engine"]
    assert set(engine) >= set(defaults["engine"])
    assert all(isinstance(engine[k], str) for k, v in defaults["engine"].items() if isinstance(v, str))
    # (what App._update_check_loop and the status do with them)
    assert math.isfinite(float(engine["lastUpdateCheck"])) and not isinstance(engine["lastUpdateCheck"], bool)
    # The cleaned config is what was written back, and it reads the same the next time.
    assert ConfigStore(path).get() == cfg


def test_good_engine_values_are_kept() -> None:
    engine = {"tag": "b9000", "backend": "cuda", "serverPath": "C:/x/llama-server.exe", "latest": "b9001",
              "lastUpdateCheck": 1700000000, "note": "why", "installedAt": "2026-01-01T00:00:00Z"}
    assert normalize({"engine": dict(engine)})["engine"] == engine


def test_a_config_oracle_cannot_make_sense_of_is_set_aside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever goes wrong while the file's contents are tidied up, Oracle still opens (with the
    defaults) and keeps the file for inspection, as it does for a file that isn't JSON."""
    path = tmp_path / "config.json"
    _write(path, {"settings": {"userName": "Jo"}})
    real = config.normalize
    calls = []

    def flaky(cfg: dict) -> dict:
        calls.append(1)
        if len(calls) == 1:
            raise AttributeError("'NoneType' object has no attribute 'get'")
        return real(cfg)

    monkeypatch.setattr(config, "normalize", flaky)
    store = ConfigStore(path)
    assert not store.unreadable and store.get()["settings"]["userName"] == ""
    assert len(list(tmp_path.glob("config.json.broken-*"))) == 1
    assert json.loads(path.read_text(encoding="utf-8"))["settings"]["userName"] == ""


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


def test_a_legacy_data_folder_with_every_file_oracle_writes_is_still_oracles(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each file Oracle keeps in its data folder (remote.json included, written once Tailscale
    has been used) must not make an old ORACLE_HOME folder look like someone else's."""
    old = tmp_path / "old"
    paths = config.Paths.at(old)
    paths.ensure()
    for f in (paths.config, paths.devices, paths.preset, paths.key, paths.hardware,
              paths.models_cache, paths.remote_state):
        f.write_text(json.dumps({"settings": {}}) if f == paths.config else "{}", encoding="utf-8")
    assert paths.remote_state.name == "remote.json"
    monkeypatch.delenv(config.ENV_HOME, raising=False)
    monkeypatch.setenv(config.LEGACY_ENV_HOME, str(old))
    assert config.custom_home() == str(old)
    (old / "sqlnet.ora").write_text("", encoding="utf-8")  # an Oracle Database file is not ours
    assert config.custom_home() == ""
