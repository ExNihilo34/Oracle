"""The country this computer is set to, as its operating system says (no network).

Oracle uses it for two small things when it does not know where the user is: which units a
number is shown in (degrees Fahrenheit and miles in the United States), and which country a
bare postal code such as "60601" belongs to.

Dependency rule: this module imports only the standard library.
"""

from __future__ import annotations

import locale
import os
import re
import sys

__all__ = ["pc_region", "region_of_locale"]

_cached: str | None = None


def region_of_locale(name: object) -> str:
    """"US" for "en_US", "en-US", "en_US.UTF-8" or "sr_Latn_RS"; "" when the name has no country."""
    if not isinstance(name, str):
        return ""
    parts = re.split(r"[_\-]", name.split(".")[0].split("@")[0])
    for part in parts[1:]:
        if re.fullmatch(r"[A-Za-z]{2}", part):
            return part.upper()
    return ""


def _windows() -> str:
    import ctypes

    kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
    buffer = ctypes.create_unicode_buffer(16)
    try:  # the "Country or region" of Windows' settings (Windows 10 1709 and later)
        if kernel.GetUserDefaultGeoName(buffer, len(buffer)) > 0 and re.fullmatch(r"[A-Za-z]{2}", buffer.value):
            return buffer.value.upper()
    except (AttributeError, OSError):
        pass
    buffer = ctypes.create_unicode_buffer(85)
    if kernel.GetUserDefaultLocaleName(buffer, len(buffer)) > 0:
        return region_of_locale(buffer.value)
    return ""


def _mac() -> str:
    try:
        from Foundation import NSLocale  # type: ignore[import-not-found]

        code = NSLocale.currentLocale().countryCode()
        if isinstance(code, str) and re.fullmatch(r"[A-Za-z]{2}", code):
            return code.upper()
    except Exception:  # noqa: BLE001 - no pyobjc, or an answer nobody expected
        pass
    return ""


def pc_region() -> str:
    """The computer's country as two upper-case letters ("US"), or "" when it can't be told.
    Asked of the operating system once; never raises."""
    global _cached
    if _cached is not None:
        return _cached
    found = ""
    try:
        if sys.platform == "win32":
            found = _windows()
        elif sys.platform == "darwin":
            found = _mac()
        if not found:
            for variable in ("LC_ALL", "LC_MESSAGES", "LANG"):
                found = region_of_locale(os.environ.get(variable, ""))
                if found:
                    break
        if not found:
            found = region_of_locale(locale.getlocale()[0] or "")
    except Exception:  # noqa: BLE001 - a guess that failed is no guess
        found = ""
    _cached = found
    return found
