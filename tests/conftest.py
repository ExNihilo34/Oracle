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
