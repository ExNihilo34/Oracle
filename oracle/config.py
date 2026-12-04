"""Oracle's folders and its config.json file."""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from collections.abc import Callable

from oracle import APP_ID

log = logging.getLogger(__name__)

DEFAULT_PORT = 8484  # gateway: web app + API on 127.0.0.1
DEFAULT_CLASSIC_PORT = 8485  # loopback-only proxy for llama.cpp's own "Llama Chat" UI
ENV_HOME = "ORACLE_LOCALAI_HOME"  # overrides the data folder (tests, portable use)
# The old name. It is also the standard variable of Oracle Database / Instant Client, so it is
# honoured only when it can't be a database home (see _legacy_home).
LEGACY_ENV_HOME = "ORACLE_HOME"
MAX_IDLE_UNLOAD_MINUTES = 7 * 24 * 60  # a week; llama.cpp reads --sleep-idle-seconds as a 32-bit int


@dataclass(frozen=True)
class Paths:
    data_dir: Path
    config: Path  # config.json
    devices: Path  # devices.json (paired devices, token hashes only)
    preset: Path  # presets.ini written for llama-server
    key: Path  # internal.key: API key shared only with llama-server
    hardware: Path  # hardware.json cache
    models_cache: Path  # models-cache.json (last folder scan)
    chats_dir: Path
    logs_dir: Path
    engine_dir: Path  # llama.cpp builds: engine/<tag>-<backend>/
    temp_dir: Path  # partial downloads

    @classmethod
    def at(cls, root: os.PathLike | str) -> Paths:
        r = Path(root)
        return cls(
            data_dir=r,
            config=r / "config.json",
            devices=r / "devices.json",
            preset=r / "presets.ini",
            key=r / "internal.key",
            hardware=r / "hardware.json",
            models_cache=r / "models-cache.json",
            chats_dir=r / "chats",
            logs_dir=r / "logs",
            engine_dir=r / "engine",
            temp_dir=r / "tmp",
        )

    @classmethod
    def default(cls) -> Paths:
        """%LOCALAPPDATA%\\Oracle on Windows; ~/.config/oracle (or the OS
        equivalent) elsewhere; ORACLE_LOCALAI_HOME overrides both.

        The old variable ORACLE_HOME is still honoured, but only for a folder that doesn't
        exist yet or holds nothing but Oracle's own files: Oracle Database and Instant Client
        set ORACLE_HOME to their own program folder."""
        env = custom_home()
        if env:
            return cls.at(env)
        return cls.standard()

    @classmethod
    def standard(cls) -> Paths:
        """The per-user data folder, ignoring the environment overrides."""
        if sys.platform == "win32":
            base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
            return cls.at(Path(base) / "Oracle")
        if sys.platform == "darwin":
            return cls.at(Path.home() / "Library" / "Application Support" / "Oracle")
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        return cls.at(Path(base) / APP_ID)

    def ensure(self) -> None:
        for d in (self.data_dir, self.chats_dir, self.logs_dir, self.engine_dir, self.temp_dir):
            d.mkdir(parents=True, exist_ok=True)


_OWN_NAMES = frozenset(Path(f).name for f in Paths.at("x").__dict__.values()) - {"x"}
_OWN_SUFFIXES = (".lock", ".broken", ".tmp")


def _legacy_home(value: str) -> str:
    """``value`` if the old ORACLE_HOME variable can be used as Oracle's data folder, else "":
    the folder doesn't exist yet, or holds nothing but Oracle's own files (and a config.json in it
    is Oracle's)."""
    p = Path(value).expanduser()
    try:
        if not p.exists() or not p.is_dir():
            return value  # not created yet (or not a folder: Paths.ensure() reports that)
        cfg = p / "config.json"
        if cfg.is_file():
            data = read_json(cfg, None)
            if not (isinstance(data, dict) and isinstance(data.get("settings"), dict)):
                return ""
        with os.scandir(p) as it:
            names = [e.name for e in it]
        ours = all(n in _OWN_NAMES or n.lower().endswith(_OWN_SUFFIXES) for n in names)
        return value if ours else ""
    except OSError:
        return ""


def custom_home() -> str:
    """The data folder named by the environment (ORACLE_LOCALAI_HOME, or a usable legacy
    ORACLE_HOME), or "" for the standard per-user folder."""
    env = os.environ.get(ENV_HOME, "").strip()
    if env:
        return env
    legacy = os.environ.get(LEGACY_ENV_HOME, "").strip()
    return _legacy_home(legacy) if legacy else ""


def default_model_folders() -> list[str]:
    home = Path.home()
    return [str(home / "Models"), str(home / ".lmstudio" / "models"), str(home / "Downloads")]


def default_settings() -> dict[str, Any]:
    return {
        "userName": "",
        "startAtLogin": True,
        "openChatOnStartup": True,
        "openAs": "app",
        "autoLoadLastModel": True,
        "modelFolders": default_model_folders(),
        "remoteMode": "off",
        "requireLoginOnPC": False,
        "idleUnloadMinutes": 0,
        "engineBackend": "auto",
        "enginePath": "",
        "checkUpdates": True,
        "digitalRain": True,
        "sendWithEnter": True,
    }


def default_config() -> dict[str, Any]:
    return {
        "version": 1,
        "settings": default_settings(),
        "lastModelId": "",
        "models": {},  # model id -> ModelSettings
        "engine": {  # which llama.cpp build is installed
            "tag": "",
            "backend": "",
            "serverPath": "",
            "installedAt": "",
            "lastUpdateCheck": 0.0,
            "latest": "",
        },
        "port": DEFAULT_PORT,
        "classicPort": DEFAULT_CLASSIC_PORT,
        "installedVersion": "",
        "downloaded": [],  # ids of models Oracle downloaded into llama.cpp's cache ("user/repo:QUANT")
    }


CHOICES = _CHOICES = {
    "openAs": ("app", "browser"),
    "remoteMode": ("off", "tailscale", "lan"),
    "engineBackend": ("auto", "cuda", "vulkan", "cpu", "hip", "sycl", "custom"),
}


def normalize(cfg: dict[str, Any]) -> dict[str, Any]:
    """Fill in anything missing or invalid, so older or hand-edited files work."""
    out = default_config()
    for k, v in cfg.items():
        if k == "settings" and isinstance(v, dict):
            out["settings"].update(v)
        elif k == "engine" and isinstance(v, dict):
            out["engine"].update(v)
        elif k in out:
            out[k] = v
    s = out["settings"]
    d = default_settings()
    for key, choices in _CHOICES.items():
        if s.get(key) not in choices:
            s[key] = d[key]
    for key, default in d.items():
        if type(s.get(key)) is not type(default):
            # bools must stay bools, lists lists, etc.
            if isinstance(default, int) and not isinstance(default, bool) and isinstance(s.get(key), (int, float)) \
                    and not isinstance(s.get(key), bool) and math.isfinite(s[key]):
                s[key] = int(s[key])
            else:
                s[key] = default
    s["idleUnloadMinutes"] = max(0, min(MAX_IDLE_UNLOAD_MINUTES, s["idleUnloadMinutes"]))
    s["modelFolders"] = [str(f) for f in s["modelFolders"] if isinstance(f, str) and f.strip()]
    if not isinstance(out["models"], dict):
        out["models"] = {}
    dl = out.get("downloaded")
    out["downloaded"] = list(dict.fromkeys(x for x in dl if isinstance(x, str) and x)) if isinstance(dl, list) else []
    for key, default in (("port", DEFAULT_PORT), ("classicPort", DEFAULT_CLASSIC_PORT)):
        p = out.get(key)
        if not isinstance(p, int) or isinstance(p, bool) or not (1 <= p <= 65535):
            out[key] = default
    if out["classicPort"] == out["port"]:
        out["classicPort"] = out["port"] + 1
    if not isinstance(out["lastModelId"], str):
        out["lastModelId"] = ""
    return out


class ConfigStore:
    """Thread-safe owner of config.json. get() returns a deep copy; update()
    applies a function to a copy and saves it atomically.

    Only a damaged file (not JSON, not an object) is set aside and replaced by the defaults. When
    the file exists but can't be read (on Windows usually another program holding it open for a
    moment), the read is retried; if it still fails, Oracle runs on the defaults in memory and
    never writes them over the file, so nothing the user set up is lost. The next update() tries
    to read the file again first."""

    READ_ATTEMPTS = 8
    READ_RETRY_SECONDS = 0.15

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.unreadable = False  # True while config.json exists but can't be read
        self._cfg = self._load()
        if not self.unreadable:
            write_json_atomic(self.path, self._cfg)

    def _read_raw(self, attempts: int) -> Any:
        """The parsed file. Raises FileNotFoundError, ValueError (damaged) or OSError (unreadable
        after ``attempts`` tries)."""
        last: OSError | None = None
        for attempt in range(attempts):
            try:
                text = self.path.read_text(encoding="utf-8")
            except FileNotFoundError:
                raise
            except OSError as e:  # e.g. PermissionError: a scanner or backup tool has it open
                last = e
                if attempt + 1 < attempts:
                    time.sleep(self.READ_RETRY_SECONDS)
                continue
            raw = json.loads(text)  # ValueError (UnicodeDecodeError is one too) = damaged
            if not isinstance(raw, dict):
                raise ValueError("config is not an object")
            return raw
        assert last is not None
        raise last

    def _load(self, attempts: int = 0) -> dict[str, Any]:
        try:
            raw = self._read_raw(attempts or self.READ_ATTEMPTS)
        except FileNotFoundError:
            return default_config()
        except ValueError:
            # Keep the broken file for inspection and start fresh so Oracle always opens.
            try:
                self.path.rename(self.path.with_name(f"{self.path.name}.broken-{int(time.time())}"))
            except OSError:
                pass
            return default_config()
        except OSError as e:
            log.error("Can't read %s (%s); using default settings until it can be read.", self.path, e)
            self.unreadable = True
            return default_config()
        self.unreadable = False
        return normalize(raw)

    def get(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._cfg)

    def update(self, fn: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        with self._lock:
            if self.unreadable:
                loaded = self._load(attempts=1)  # (no waiting here: update() runs on the event loop)
                if not self.unreadable:
                    self._cfg = loaded
            nxt = copy.deepcopy(self._cfg)
            fn(nxt)
            nxt = normalize(nxt)
            if not self.unreadable:
                write_json_atomic(self.path, nxt)
            self._cfg = nxt
            return copy.deepcopy(nxt)


def write_json_atomic(path: os.PathLike | str, value: Any) -> None:
    data = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    write_bytes_atomic(path, data.encode("utf-8"))


def write_bytes_atomic(path: os.PathLike | str, data: bytes) -> None:
    """Write via a temp file in the same folder + rename, so a crash never
    leaves a half-written file. Retries the rename briefly on Windows, where
    antivirus scanners can hold files open for a moment."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{p.name}.tmp-", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(10):
            try:
                os.replace(tmp, p)
                break
            except PermissionError:
                if sys.platform != "win32" or attempt == 9:
                    raise
                time.sleep(0.02 * (attempt + 1))
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def read_json(path: os.PathLike | str, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, OSError):
        return default
