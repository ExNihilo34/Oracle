from __future__ import annotations

import json
import logging

import pytest

from oracle import main as m
from oracle.config import ENV_HOME, Paths


def test_parse_args_defaults_and_flags():
    a = m.parse_args([])
    assert not a.headless and not a.autostart and a.port == 0
    a = m.parse_args(["--autostart", "--headless", "--no-window", "--port", "9100", "--home", "x"])
    assert a.autostart and a.headless and a.no_window and a.port == 9100 and a.home == "x"
    with pytest.raises(SystemExit):
        m.parse_args(["--port", "70000"])


def test_instance_name_default_vs_custom_home(tmp_path, monkeypatch):
    assert m._instance_name(Paths.at(tmp_path)) == "OracleLocalAI"
    name_a = m._instance_name(Paths.at(tmp_path / "a"), custom_home=True)
    name_b = m._instance_name(Paths.at(tmp_path / "b"), custom_home=True)
    assert name_a.startswith("OracleLocalAI-") and name_a != name_b
    # --home pointing at the standard folder is the normal install: the installer must find it.
    assert m._instance_name(Paths.standard(), custom_home=True) == "OracleLocalAI"


def test_oracle_database_home_is_not_used_as_data_folder(tmp_path, monkeypatch):
    """Oracle Database / Instant Client set ORACLE_HOME to their own program folder."""
    from oracle import config

    db_home = tmp_path / "dbhome_1"
    (db_home / "bin").mkdir(parents=True)
    (db_home / "network" / "admin").mkdir(parents=True)
    monkeypatch.delenv(ENV_HOME, raising=False)
    monkeypatch.setenv(config.LEGACY_ENV_HOME, str(db_home))
    assert config.custom_home() == ""
    assert Paths.default().data_dir == Paths.standard().data_dir
    # A data folder made by an older Oracle through ORACLE_HOME still works...
    ours = tmp_path / "ours"
    (ours / "chats").mkdir(parents=True)
    (ours / "config.json").write_text(json.dumps({"settings": {}}), encoding="utf-8")
    (ours / "OracleLocalAI.lock").write_text("1", encoding="utf-8")
    monkeypatch.setenv(config.LEGACY_ENV_HOME, str(ours))
    assert config.custom_home() == str(ours)
    # ...but a foreign config.json is not Oracle's.
    (ours / "config.json").write_text("[1, 2]", encoding="utf-8")
    assert config.custom_home() == ""
    # The new variable always wins.
    monkeypatch.setenv(ENV_HOME, str(db_home))
    assert config.custom_home() == str(db_home)


def test_local_url_reads_config_without_store(tmp_path):
    p = Paths.at(tmp_path)
    assert m._local_url(p) == ("http://127.0.0.1:8484/", True)
    p.config.write_text(json.dumps({"port": 9001, "settings": {"openAs": "browser"}}), encoding="utf-8")
    assert m._local_url(p) == ("http://127.0.0.1:9001/", False)
    assert m._local_url(p, 9002)[0] == "http://127.0.0.1:9002/"


class _Ring:
    def __init__(self):
        self.lines: list[str] = []

    def write(self, line: str) -> None:
        self.lines.append(line)


def test_ring_handler_buffers_until_attached():
    h = m._RingHandler()
    h.setFormatter(logging.Formatter("%(message)s"))
    logger = logging.getLogger("oracle.test.ring")
    logger.addHandler(h)
    logger.setLevel(logging.INFO)
    try:
        logger.info("early")
        ring = _Ring()
        h.attach(ring)
        logger.info("late")
    finally:
        logger.removeHandler(h)
    assert ring.lines == ["early", "late"]


def test_setup_logging_writes_file(tmp_path):
    p = Paths.at(tmp_path)
    p.ensure()
    root = logging.getLogger()
    old = list(root.handlers), root.level
    try:
        m.setup_logging(p, verbose=False)
        logging.getLogger("oracle.test").info("hello file")
        for h in root.handlers:
            h.flush()
        assert "hello file" in (p.logs_dir / "oracle.log").read_text(encoding="utf-8")
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
            h.close()
        for h in old[0]:
            root.addHandler(h)
        root.setLevel(old[1])
