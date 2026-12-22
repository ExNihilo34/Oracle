"""Names of places written in one way, so that they can be compared.

* ``plain(text)``: lower case, without accents and punctuation.
* ``norm(text)``: the same, and the words that are written short or in full are one
  ("St. Petersburg", "Saint Petersburg").
* ``without_codes(text)``: the words of an address, without house numbers and postal codes.

Dependency rule: this module imports the standard library only.
"""

from __future__ import annotations

import re
import unicodedata

__all__ = ["SHORT_WORDS", "norm", "plain", "without_codes"]

# Words in the names of towns that are written short or in full. Open-Meteo has each town under one
# of the ways, or finds it by one (seen on a real PC: "St. Petersburg" is only the one in Florida and
# "St Petersburg" only the one in Russia, "Mt Vernon" and "Ft. Worth" are nothing).
SHORT_WORDS = {"saint": "st", "sankt": "st", "mount": "mt", "fort": "ft"}
_MODIFIERS = re.compile("[\u02b9-\u02c1]")  # the ʻokina and other apostrophes that count as letters


def plain(text: object) -> str:
    """For comparing words: lower case, no accents, no punctuation, single spaces."""
    if not isinstance(text, str):
        return ""
    bare = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    bare = _MODIFIERS.sub("", bare)  # ("Oʻahu" is "Oahu", "Hawaiʻi" is "Hawaii")
    return " ".join(re.sub(r"[^\w]+", " ", bare.casefold()).split())


def norm(text: object) -> str:
    """For comparing names of places: ``plain``, and the words that are written short or in full
    are one ("St. Petersburg", "Saint Petersburg"; "Mt. Vernon", "Mount Vernon")."""
    return " ".join(SHORT_WORDS.get(word, word) for word in plain(text).split())


def without_codes(text: str) -> list[list[str]]:
    """The words between each two commas, but for those with a digit in them: ``[["London"], ["UK"]]``
    for "London TW6 2GW, UK". Where nothing else stands between two commas, nothing is kept."""
    parts = ([word for word in part.split() if not any(map(str.isdigit, word))] for part in text.split(","))
    return [words for words in parts if words]
