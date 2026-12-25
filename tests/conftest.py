import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from oracle.config import ENV_HOME, LEGACY_ENV_HOME  # noqa: E402 - needs the sys.path entry above

os.environ.setdefault(ENV_HOME, str(ROOT / ".pytest-oracle-home"))
# The old name is also Oracle Database's own variable: one set on a developer's PC must not
# change which folder the tests use. tests/test_main.py covers the legacy rule itself.
os.environ.pop(LEGACY_ENV_HOME, None)

# No test asks a live service on the internet (oracle.live): a request ends as "not connected"
# unless the test gives the Fetcher a network of its own. Set here, before anything starts, so
# an Oracle that a test starts as a program of its own keeps to it too.
os.environ.setdefault("ORACLE_NO_LIVE_INFO", "1")

import pytest  # noqa: E402

from oracle import artifacts as _artifacts  # noqa: E402
from oracle import toolkit as _toolkit  # noqa: E402

ARTIFACT_GUIDE = _artifacts.GUIDE  # the real text, for the tests that are about it


@pytest.fixture(autouse=True)
def _plain_system_message(request, monkeypatch):
    """Since Oracle 2.1 every reply's system message tells the model how to make an artifact.
    The tests written before that describe requests without it, and most tests are not about
    it, so the text is empty unless a test asks for it with ``@pytest.mark.artifact_guide``."""
    if request.node.get_closest_marker("artifact_guide") is None:
        monkeypatch.setattr(_artifacts, "GUIDE", "")


@pytest.fixture(autouse=True)
def _replies_as_before_oracle_26(request, monkeypatch):
    """Since Oracle 2.6 every ordinary reply may use Oracle's own tools (earlier chats, the
    memory, reminders, running a program), and every message of the user tells the model when
    it was sent. The tests written before that describe requests without either, and most tests
    are not about them, so both are off unless a test (or its whole file, with ``pytestmark``)
    asks for them with ``@pytest.mark.oracle26``."""
    if request.node.get_closest_marker("oracle26") is None:
        monkeypatch.setattr(_toolkit.Toolkit, "_own_tools", lambda self, chat: [])
        monkeypatch.setattr(_toolkit.Toolkit, "_tells_time", lambda self: False)


@pytest.fixture(autouse=True)
def _replies_as_before_oracle_32(request, monkeypatch):
    """Since Oracle 3.4 every ordinary reply may use the live tools (the weather, places, the
    news, the time, routes, money, prices, scores), and its system message says where the user
    is. The tests written before that describe requests without either, and most tests are not
    about them, so both are off unless a test (or its whole file, with ``pytestmark``) asks for
    them with ``@pytest.mark.oracle34``. (No test looks the user's place up on the internet:
    ``App`` leaves that to the tests that give it a place.)"""
    if request.node.get_closest_marker("oracle34") is None:
        monkeypatch.setattr(_toolkit.Toolkit, "_live_tools", lambda self, chat, *, web, from_pc: [])
        monkeypatch.setattr(_toolkit.Toolkit, "_whereabouts", lambda self, chat, *, away: "")


@pytest.fixture(autouse=True)
def _no_models_of_this_computer(tmp_path_factory, monkeypatch):
    """The folder with downloaded models is one that doesn't exist, as on GitHub's machines, never
    the person's own: there a test's made-up model counts as deleted, and a test could touch real
    ones. (The tests about that folder set or clear these variables themselves.)"""
    monkeypatch.setenv("LLAMA_CACHE", str(tmp_path_factory.getbasetemp() / "no-models-here"))


@pytest.fixture(autouse=True)
def _not_a_mac_unless_asked(monkeypatch):
    """winsys takes its macOS branches when ``IS_MAC`` is True. The tests that are about the Mac
    set it themselves (tests/test_macsys.py); every other test describes Windows or the plain
    fallback, the same on a Mac as on Linux, and must never put up a real Mac dialog or write a
    real LaunchAgent."""
    from oracle import winsys

    monkeypatch.setattr(winsys, "IS_MAC", False)
