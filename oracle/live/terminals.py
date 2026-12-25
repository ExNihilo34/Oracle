"""The terminals of airports: which buildings passengers go in by, and what people call them.

OpenStreetMap marks the buildings of an airport with gates or counters in them as
``aeroway=terminal``. That is more than the ones somebody can be driven to, and their names are
written in many ways. Seen at forty airports in December 2026:

* Heathrow's Terminal 5 is "Heathrow Terminal 5", and beside it stand "Heathrow Terminal 5B" and
  "Heathrow Terminal 5C", which have gates and no way in from the street. Madrid's "Terminal 4S"
  is two kilometres from Terminal 4, on the other side of the runways.
* Terminal 5 is there twice: as the building, and as all three of them, with its middle at the
  gates.
* O'Hare has a "Terminal 2 (Building #4)" and a "Terminal 1 - International - Concorse C",
  Frankfurt a "Terminal 1 Flugsteig A", Los Angeles a "T4-TBIT Connector".
* The terminal of Richmond is called "Richmond International Airport", and the ones of Orly are
  "Orly 1 et 2", "Orly 3" and "Orly 4".
* Others are for cargo or private planes, and many have no name.

* ``pick(spots, …)`` makes the list of it that passengers know: one entry for each terminal, under
  the name it is said by, at the point of its main building. The one that was asked for comes
  first, else the largest: the airline says which one a flight uses, and most flights use the
  large ones.
* ``told(words)`` finds the terminal in what somebody typed: "JFK T4", "the Delta terminal at
  LaGuardia", "Heathrow departures".

Dependency rule: this module imports the standard library and ``oracle.live.words``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import replace
from string import ascii_lowercase
from typing import Any

from oracle.live.words import plain

__all__ = ["UNNAMED", "is_terminal", "pick", "told"]

UNNAMED = "Terminal"  # what a building without a name is called by the lists it comes from

_WORD = r"(?:termina(?:l(?:e?s|i)?|is|ux)|aerogares?|aerostazion[ei]|терминал|термінал|τερματικο\w*)"
_MARK = r"(?:\d{1,2}(?:\.\d)?(?:[A-Za-z]|\s[A-Z]$)?|[A-Z])(?![\w'’])"  # "2", "2E", "1.5", "B"
_AND = r"\s*(?:[,/&]|and|et|und|y|e)\s*"
_MARKS = rf"({_MARK}(?:{_AND}{_MARK})*)"
_EAST = r"(?:旅客|여객)?(?:ターミナル|航站[楼樓]?|터미널)"
_MARKED = tuple(map(re.compile, (  # in the order they count
    rf"(?i:{_WORD})[\s-]*{_MARKS}",  # "Terminal 2E"
    r"\bT\s?(\d{1,2}[A-Z]?)\b",  # "T5"
    r"\b([A-Z]|\d{1,2})\s(?i:terminal)\b",  # "B Terminal"
    rf"(\d{{1,2}})[号號]?{_EAST}",  # "第1旅客ターミナル"
)))
_NUMBERED = re.compile(rf"\S.*?\s(\d{{1,2}}(?:{_AND}\d{{1,2}})*)")  # "Orly 1 et 2"
_ONE_MARK = re.compile(_MARK)
_SAYS_TERMINAL = re.compile(rf"{_WORD}|{_EAST}", re.IGNORECASE)
_SAYS_AIRPORT = re.compile(r"\b(?:air ?port|flughafen|aeropuerto|aeroporto|aeroport|luchthaven|lufthavn|flygplats|"
                           r"lentoasema|havalimani|lotnisko|letiste|аэропорт)\b|空港|机场|機場|공항", re.IGNORECASE)
# (The next three are looked for in ``plain`` words.)
_NOT_FOR_ALL = re.compile(
    r"\b(?:air|luft)?(?:cargo\w*|freight|fracht\w*|carga|fret|mail|express|aviation|private|prive|executive|ejecutiv[ao]|affaires|"
    r"business|first ?class|jets?|vip|royal|regierungs?\w*|government|military|navy|army|heli\w+|flight support|fbo|hangars?|"
    r"maintenance|old|former|closed|disused|bus|ferry|cruise|rail|train|airail|parking|rental|hotel|crew|staff|"
    r"seaplanes?|containers?)\b")
_AT_THE_GATES = re.compile(
    r"\b(?:conc\w*rses?|satell?it\w*|piers?|jetees?|flugsteige?|gates?|portes?|boarding|airside|docks?|bridge\w*|"
    r"connectors?|links?|lounges?|arrivals?|arrivees?|ankunft|llegadas|baggage|ticketing|counters?)\b")
_NOT_A_HALL = re.compile(r"\b(?:cent(?:er|re)|tower|offices?|administration|control|school|club|museum|station|fire|police)\b")
_ABROAD = re.compile(r"\binterna[tcz]")
_AT_HOME = re.compile(r"\bdomesti")
# Words that say nothing about which terminal it is, and the ones that do.
_NOTHING_NEW = frozenset({
    "building", "gebaude", "batiment", "edificio", "passenger", "passengers", "pasajeros", "passagers", "airline", "airlines",
    "air", "airport", "main", "the", "of", "at", "de", "du", "des", "del", "di", "la", "le", "el"})
_WHICH = frozenset({"main", "north", "south", "east", "west", "central", "international", "domestic", "new"})
_SPLIT = re.compile(r"\s*[,(/|–]|\s-\s")
_GAP = re.compile(r"[\s,:–-]*")

# What somebody types: "Terminal 5", "terminal b", "T4", "Terminals 1 and 2", "Terminal 2 West", and
# with it what the map says in brackets ("Terminal 5 (international)", and not the code in
# "Terminal 5 (ORD)");
_BEFORE = r"[\s,(]*(?:\bthe\s+)?\b"
_BY_MARK = re.compile(
    rf"{_BEFORE}(?:(?:(?:terminals?|a[ée]rogares?)\s*|T\s?(?=\d))(\d{{1,2}}(?:\.\d|\s?[a-z])?)\b"
    r"(?:\s*(?:[,/&]|and|et)\s*\d{1,2}[a-z]?\b)*|terminal\s+([a-z])(?![\w'’]))"
    r"(?:[\s-]+(?:north|south|east|west)\b)?(?:\s*\((?-i:(?![A-Z]{3}\b))[^()]*\))?[\s,)-]*", re.IGNORECASE)
_BY_SIDE = re.compile(rf"{_BEFORE}(north|south|east|west|international|domestic)\s+terminal\b[\s,)-]*|"
                      r"^(?:the\s+)?(international|domestic)\s+(?:arrivals?|departures?)\b", re.IGNORECASE)
# the gates of a concourse are behind the one door of a terminal, and "departures" says no more
# than that somebody travels;
_A_GATE = re.compile(r"[\s,(-]*\b(?:concourse\s+(?:\d{1,2}|[a-z])|gate\s+[a-z]?\d{1,3}[a-z]?)\b[\s,)-]*", re.IGNORECASE)
_ANY_DOOR = r"(?:(?:the|my|our)\s+)?(?:terminals?|departures?|arrivals?|baggage\s+claim)(?:\s+(?:building|level|hall))?"
_DOORS = re.compile(rf"[\s,-]+{_ANY_DOOR}$|^{_ANY_DOOR}(?=\s+(?:at|of|in)\s|\s*,)|^(?:arrivals|departures)\s", re.IGNORECASE)
# and one with a name of its own, or an airline's: "the McNamara Terminal at DTW", which between
# commas can be in any language. ("Terminal Drive" is a street.)
_NAMED = re.compile(rf"{_WORD}(?:\s+(?:building|(?:inter)?na[cz]ional\w*|domesti\w+|nord|norte|sud|sul|sur|est|este|leste|"
                    r"oeste|ouest|ovest|principal|central))?$", re.IGNORECASE)
_BY_NAME = re.compile(r"\sterminal(?:\s+building)?\b(?!\s+(?:to|from|for)\b)", re.IGNORECASE)
_THE = re.compile(r"^(?:the|my|our)\s+", re.IGNORECASE)
_NO_NAME = frozenset({"at", "of", "in", "to", "from", "near", "the", "my", "our", "and", "for"})
_PARTS = re.compile(r"\s*,\s*|(?<=\))\s+")
MOST_WORDS = 4  # "American Airlines", "Warren Cleage Evans"


def told(words: str, most: int = MOST_WORDS) -> Iterator[tuple[str, str, str, bool]]:
    """The ways to take a terminal off some words, the surest first: the words in front of it, what
    it is called ("Terminal 2E", "North Terminal", "McNamara Terminal", and "" where the words only
    say that it is one), the words behind it, and whether it is clear where its name begins. (In
    "DTW McNamara Terminal" it isn't, and "Green Bay terminal" could be the Bay Terminal at
    Green.) ``most``: how many words its own name can have."""
    marked = _BY_MARK.search(words)
    for found in filter(None, (marked, _BY_SIDE.search(words))):
        front, back = words[:found.start()], words[found.end():]
        yield front, _called(found), back, True
        if most and front and _NOT_FOR_ALL.search(plain(front)) is None:
            yield "", _called(found), back, True  # ("Harvey Milk Terminal 1 at SFO")
    parts = [part for part in _PARTS.split(words) if part]
    part = next((part for part in parts if _NAMED.search(_bare(part)) is not None), "")
    if part and _NOT_FOR_ALL.search(plain(part)) is None:  # ("Denver airport, Jeppesen Terminal, Colorado")
        parts.remove(part)
        yield ", ".join(parts), _its_own(part), "", True
    for found in filter(None, (_A_GATE.search(words), _DOORS.search(words))):
        yield words[:found.start()], "", words[found.end():], True
    found = marked or _BY_NAME.search(words)
    before = _THE.sub("", words[:found.start()]).split() if found is not None else []
    for count in range(1, min(len(before), most) + 1):
        name = " ".join(before[-count:])
        if before[-count].lower() in _NO_NAME or before[-count][-1] in ",)" or _NOT_FOR_ALL.search(plain(name)) is not None:
            break
        if len(before) == count + 1 and len(before[0]) == 3 and not before[0].isupper():
            continue  # ("DTW McNamara Terminal", and "Los Angeles terminal" is not in Lagos, LOS)
        name = _called(found) if found is marked else _its_own(f"{name}{found.group()}")
        yield " ".join(before[:-count]), name, words[found.end():], not name or bool(words[found.end():])


def _called(found: re.Match[str]) -> str:
    """"Terminal 2E" for "terminal 2 e", "North Terminal" for "north terminal"."""
    which = next(filter(None, found.groups()))
    return f"Terminal {which.replace(' ', '').upper()}" if found.re is _BY_MARK else f"{which.capitalize()} Terminal"


def _its_own(name: str) -> str:
    """A terminal's own name as it was typed, "" when it only says that it is one."""
    return re.sub(r"\s+building$", "", _THE.sub("", name), flags=re.IGNORECASE) if _telling(name) else ""


def pick(spots: Iterable[Any], airport: str, town: str = "", wanted: str = "") -> list[Any]:
    """The terminals of an airport that passengers go in by, out of what the map has there
    (``maps.Spot``): the one that was asked for first (``wanted``: "Terminal 5", "McNamara
    Terminal"), then the larger ones, and one for flights abroad after the others. Their names
    are the short ones people say; one that needs none, because it is the only one, is called "".
    ``airport`` and ``town``: what the airport is called and where it is, since a terminal's name
    can repeat that."""
    own = frozenset(plain(f"{airport} {town}").split())
    halls: dict[tuple[str, ...], list[tuple[tuple, Any, str]]] = {}  # the pieces of each terminal
    whole, unnamed = [], []
    for spot in spots:
        name = "" if spot.name in (UNNAMED, spot.brand) else spot.name
        if _NOT_FOR_ALL.search(plain(name or spot.brand)):
            continue
        if not name:
            unnamed.append(replace(spot, name=""))
            continue
        said = _said(name, own)
        if said is None:
            continue
        label, marks, more = said
        if not label:
            whole.append(replace(spot, name=""))
            continue
        # (The piece with the plainest name is the main building: "Terminal 1" and not "Terminal 1
        # Flugsteig A". One that is made up of several has its middle anywhere.)
        rank = (more, spot.osm.startswith("relation/"), -spot.size, spot.distance_km)
        halls.setdefault(marks or (plain(label),), []).append((rank, replace(spot, name=label), name))
    if not halls:
        return sorted(whole or unnamed, key=lambda spot: (-spot.size, spot.distance_km))[:1]
    listed = []
    for key, pieces in halls.items():
        _rank, main, _name = min(pieces, key=lambda piece: piece[0])
        # O'Hare has a "Terminal 1 - International - Concorse C", and its international one is
        # Terminal 5: what a terminal is called counts more than what else the map says.
        fits = max(2 * _fits(main.name, wanted), *(2 * _fits(name, wanted) - 1 for _rank, _spot, name in pieces))
        part_of = (key[0].rstrip(ascii_lowercase),)
        if part_of != key and part_of in halls and fits < 6:
            continue  # (5B and 5C at Heathrow have no doors of their own)
        if fits == 5:  # ("Terminal 1 (Lindbergh)")
            main = replace(main, name=f"{main.name} ({re.sub(' terminal$', '', wanted, flags=re.IGNORECASE)})")
        listed.append((-fits, _ABROAD.search(plain(main.name)) is not None, -max(spot.size for _rank, spot, _name in pieces),
                       main.distance_km, main))
    return [main for *_order, main in sorted(listed, key=lambda one: one[:-1])]


def is_terminal(name: str, wanted: str) -> bool:
    """Is this the name of the terminal that was asked for ("Terminal 2", "North Terminal")? The
    ones that are parts of it are as well ("Terminal 2E")."""
    return _fits(name, wanted) >= 2


def _fits(name: str, wanted: str) -> int:
    """3: it is the terminal that was asked for. 2: a part of it. 1: it has that one as a part
    ("Terminal 2", when 2E was asked for). 0: another one."""
    asked, marks, best = _marks(wanted), _marks(name), 0
    if not asked:  # ("North Terminal", "McNamara Terminal")
        which = _telling(wanted)
        if which in (["international"], ["domestic"]):
            return 3 if (_ABROAD if which[0] == "international" else _AT_HOME).search(plain(name)) is not None else 0
        # ("Evans" is the Warren Cleage Evans Terminal, and "American" not the American Eagle one.)
        own = [word for word in _telling(name) if word not in marks and (word in which or word not in _WHICH)]
        return 3 if which and own[-len(which):] == which else 0
    for mark in marks:
        if mark == asked[0]:
            return 3
        if mark.startswith(asked[0]) and mark[len(asked[0]):].isalpha():
            best = 2
        elif asked[0].startswith(mark) and asked[0][len(mark):].isalpha():
            best = 1
    return best


def _bare(text: str) -> str:
    """The text without accents, letter for letter. (Capitals and signs stay: "Terminal
    d'Affaires" is no Terminal D.)"""
    out = []
    for letter in text:
        apart = "".join(ch for ch in unicodedata.normalize("NFKD", letter) if not unicodedata.combining(ch))
        out.append(apart if len(apart) == 1 else letter)
    return "".join(out)


def _telling(name: str) -> list[str]:
    """The words of a name that can say which terminal it is: ["mcnamara"] for "the McNamara Terminal"."""
    return [word for word in plain(_SAYS_TERMINAL.sub(" ", _bare(name))).split() if word not in _NOTHING_NEW]


def _mark(name: str) -> re.Match[str] | None:
    """Where the numbers or letters of the terminals are in a name (``_bare``)."""
    found = next(filter(None, (pattern.search(name) for pattern in _MARKED)), None)
    return _NUMBERED.fullmatch(name) if found is None and _SAYS_TERMINAL.search(name) is None else found


def _marks(name: str) -> tuple[str, ...]:
    """The numbers or letters of the terminals in a name, in small letters: ("2e",) for "Terminal
    2E", ("1", "2") for "Terminals 1 & 2" and "Orly 1 et 2"."""
    found = _mark(_bare(name))
    return tuple(mark.replace(" ", "").lower() for mark in _ONE_MARK.findall(found.group(1))) if found is not None else ()


def _said(name: str, own: frozenset[str]) -> tuple[str, tuple[str, ...], int] | None:
    """What people call a building on an airfield, given its name on the map: the short name of the
    terminal ("" when its name only says that it is one), its marks, and how many words the map
    has beside that. None when passengers don't go in there. ``own``: the words of the airport's
    own name."""
    bare = _bare(name)
    airport, says = _SAYS_AIRPORT.search(bare), _SAYS_TERMINAL.search(bare)
    if airport is not None and says is not None and airport.end() <= says.start():
        begin = _GAP.match(bare, airport.end()).end()  # type: ignore[union-attr]
        name, bare = name[begin:], bare[begin:]  # ("Dulles International Airport, Main Terminal")
        says = _SAYS_TERMINAL.search(bare)
    words, marks, mark = plain(name), _marks(name), _mark(bare)
    if mark is not None and mark.re is _NUMBERED:  # ("Orly 3", and not "Building 3")
        whose = set(_telling(name[:mark.start(1)]))
        if not whose or not whose <= own:
            return None
    if marks:
        which = [mark.upper() for mark in marks]
        label = f"Terminals {', '.join(which[:-1])} and {which[-1]}" if which[1:] else f"Terminal {which[0]}"
        sort = " (international)" if _ABROAD.search(words) else " (domestic)" if _AT_HOME.search(words) else ""
        return label + sort, marks, sum(word not in own for word in _telling(name))
    if _AT_THE_GATES.search(words):
        return None
    if says is not None:
        short = name[:says.end()] if says.start() else _SPLIT.split(name)[0]
        same = own.issuperset(_telling(short)) and _WHICH.isdisjoint(plain(short).split())
        return "" if same else short, (), 0
    if (airport is not None or own.issuperset(words.split())) and _NOT_A_HALL.search(words) is None:
        return "", (), 0
    return None
