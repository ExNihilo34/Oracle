"""What could go badly wrong with an action (Oracle 3.8).

Every function here looks at one action a reply wants to take and names its risk: one of the words
in ``WHY``, or "" when it is an ordinary action. ``oracle.autopilot`` decides from that whether the
person is asked. No model has a say in it: what a model writes about its own action proves nothing.

Named are the actions that can't be taken back or that reach beyond this computer: trading and
money, what the person put on their own list, passwords and keys, deleting for good, changes to how
the computer works, stopping other programs, sending something out, working on another computer, and
running what was just downloaded or can't be read. Everything else is ordinary: a file changed in a
shared folder (Oracle keeps the old version for a week), a script, a build, tests, a server.

These are rules about text, not a sandbox. They catch what a well-meaning model does by mistake and
the common ways a bad instruction in a web page would try to use one. A command that is written to
get past them can; that is why "Ask" stays the setting a new Oracle starts with.

``command`` also reads what a command starts (``oracle.starts``): what ``bot.py`` does counts as much
as the line that starts it. Nothing here logs a command, a path or a file's text.
"""

from __future__ import annotations

import ast
import builtins
import os
import re
import sys
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from oracle import startnames, starts
from oracle.rewrites import without_rewrites
from oracle.shortcuts import read_shortcut

# The risk -> how the question explains itself ("Oracle is asking because ..."). The word travels
# between two machines (``oracle.reach``); a machine that doesn't know a word asks.
WHY = {
    "money": "it may affect trading, real money or live mode",
    "hidden": "it can't rule out that this starts a trading program",
    "listed": "it touches something on your “Always ask about” list",
    "secret": "it may reach passwords or keys",
    "fetched": "it runs something straight from the internet",
    "unreadable": "what it does is hidden",
    "delete": "it deletes something for good",
    "system": "it changes how the computer works",
    "stops": "it stops a program",
    "sends": "it sends something out",
    "remote": "it works on another computer",
    "oracle": "it changes Oracle itself",
    "sensitive": "the window is a sensitive one",
    "types": "it types something that looks like a command",
    "controls": "it uses the mouse and keyboard by itself",
}
UNKNOWN = "Oracle can't tell what it does"
# Asked about in every mode, also when the person chose not to be asked: only they decide these.
# ("hidden": a program is started that nobody can look into, so it could be a trading one.)
ALWAYS = frozenset({"money", "listed", "hidden"})

MAX_LISTED = 40
MAX_LIST_CHARS = 1_000


def listed_words(setting: object) -> tuple[str, ...]:
    """The setting ``alwaysAsk`` ("Broker bot, D:\\\\Ledger"): its words, lower case."""
    if not isinstance(setting, str):
        return ()
    words = (" ".join(part.split()).lower() for part in re.split(r"[,;\n]", setting[:MAX_LIST_CHARS]))
    return tuple(dict.fromkeys(word for word in words if len(word) >= 2))[:MAX_LISTED]


def is_listed(texts: Iterable[str], words: Sequence[str]) -> bool:
    """Does one of these texts name something on the person's list? (Whole words; / and \\ are one.)"""
    if not words:
        return False
    joined = "\n".join(t for t in texts if isinstance(t, str)).lower().replace("/", "\\")
    return any(re.search(r"(?<![a-z0-9])" + re.escape(word.replace("/", "\\")) + r"(?![a-z0-9])", joined)
               for word in words)


# ---------------------------------------------------------------------------
# Trading and money
# ---------------------------------------------------------------------------

_ON, _OFF = r"[\"']?\s*[=:]\s*[\"']?(?:true|1|yes|on)\b", r"[\"']?\s*[=:]\s*[\"']?(?:false|0|no|off)\b"
_MONEY = re.compile(
    r"(?<![a-z])(?:"
    r"robinhood|robin_stocks|coinbase|binance|kraken|bitstamp|kucoin|bybit|alpaca(?:[_-]trade[_-]api|[_-]py)|kalshi|polymarket|"
    r"e[*-]?trade|schwab|ibkr|ib_insync|interactive ?brokers|webull|tradestation|metatrader\d?|oanda|ccxt|brokerages?|"
    r"paypal|venmo|zelle|stripe|"
    r"trading|traders?|trades?(?![- ]?offs?)|"
    r"(?:place|submit|create|cancel|execute|market|limit|buy|sell)[_ -]?(?:(?:crypto|equity|stock|option|market|limit|buy|sell)"
    r"[_ -]?)?orders?|"
    r"crypto(?:currency|currencies)|crypto[_ -]?(?:order|bot|wallet|account)s?|"
    r"stop[_ -]?loss|take[_ -]?profit|withdraw(?:al|als|s)?|wire[_ -]transfers?|"
    r"(?:send|move|transfer)[_ -]?(?:money|funds|payment)|"
    r"real[_ -]?money|live[_ -]?(?:mode|trad\w*|money|account|orders?)|go[_ -]?live|"
    r"paper[_ -]?(?:trad\w*|mode|account)|"
    r"live" + _ON + r"|(?:trading[_ -]?)?mode[\"']?\s*[=:]\s*[\"']?live\b|"
    r"(?:paper|dry[_ -]?run|simulat(?:e|ed|ion))" + _OFF + r"|"
    r"leverage[\"']?\s*[=:]|"
    r"(?:max|daily|weekly|monthly|limit|cap|risk)[_ -]?(?:\w+[_ -]){0,3}(?:usd|loss|spend(?:ing)?|notional|dollars?|exposure|"
    r"drawdown|stake|bankroll|(?:order|trade|position)[_ -]?size|orders?[_ -]?usd)|"
    r"(?<![_-])budget(?:[_ -]?(?:usd|dollars?)|[\"']?\s*[=:]\s*[\"']?\$?\d)|(?:daily|monthly|trade|spending)[_ -]budget"
    r")(?![a-z])|(?<!\S)--(?:live|real|no-(?:dry-run|paper))(?![\w-])", re.I)
_MONEY_WINDOW = re.compile(
    r"(?<![a-z])(?:bank(?:ing)?|pay(?:ment|ments|ing)?|checkout|check out|brokers?|invest(?:ing|ments?)?|wallet|portfolio(?! (?:web|site|design|template|project|page))|"
    r"place (?:your )?order|buy now|cart|billing)(?![a-z])", re.I)
# Names that hardly any program has in it that doesn't trade: brokers and exchanges, the libraries for
# them, orders. For what lies near a program, and for the inside of one that can't be read.
_BROKERS = (
    "robin_stocks", "robinhood", "ccxt", "alpaca_trade_api", "alpaca-py", "alpaca.trading", "alpaca.markets", "ib_insync", "ib_async",
    "ibapi", "interactivebrokers", "kalshi", "polymarket", "py_clob_client", "coinbase", "binance", "krakenex", "api.kraken.com", "bybit",
    "kucoin", "bitstamp", "bitfinex", "okx.com", "api.gemini.com", "hyperliquid", "schwab", "tdameritrade", "webull", "tastytrade",
    "tradestation", "tradier", "metatrader", "oanda", "etrade", "questrade", "kiteconnect", "freqtrade", "hummingbot", "lumibot",
    "place_order", "placeorder", "submit_order", "submitorder", "create_order", "createorder", "live_trading", "livetrading",
    "paper_trading", "papertrading", "sk_live_")
_NEAR = re.compile(r"(?<![a-z])(?:" + "|".join(re.escape(name) for name in _BROKERS) + r")", re.I)


def _names_a_broker(text: str) -> bool:
    plain = text.lower()  # (looking for the names one by one is 20 times as fast as the pattern: whole projects are read)
    return any(name in plain for name in _BROKERS) and bool(_NEAR.search(text))


def is_money(text: str) -> bool:
    return bool(_MONEY.search(text)) or _names_a_broker(text)


# Words that a command or a setting has when it is about money, but a program also without: a window's
# ``root.withdraw()``, ``DRY_RUN="false"`` in a script that copies files.
_LOOSE = re.compile(r"withdraws?|(?:dry[_ -]?run|simulat).*", re.I | re.S)
_ABOUT = re.compile(
    r"(?<![a-z])(?:bots?|banks?|pay(?:ments?|outs?|ee|ing)?|wallets?|balances?|brokers?|prices?|"
    r"orders|order[_ -]?(?:ids?|types?|sizes?|books?|status|qty)|positions|(?:open|close|max)[_ -]?position|position[_ -]?(?:ids?|sizes?)|"  # (a list has an order, a window a position)
    r"usdt?|usdc|eur|dollars?|btc|eth|coins?|crypto|stocks?|tickers?|portfolios?|profits?|loss(?:es)?|buy|sell|bids?|"
    r"funds?|money|cash|deposits?|exchanges?|markets?|strateg(?:y|ies)|equity|bets?|stakes?|amounts?)(?![a-z])", re.I)


# Words for a subject. A game has a trader and an article a cryptocurrency; what really trades also goes
# online and signs in there. (Oracle 3.11.1: before, any program with one of these words was asked about.)
_TOPIC = re.compile(r"trading|traders?|trades?|crypto.*|paypal|venmo|zelle|stripe|kraken|(?:daily|monthly|trade|spending)?[_ -]?budget.*|"
                    r"leverage.*", re.I | re.S)
# Names of brokers and exchanges: a program that can only calculate and write files may write about them.
_BRAND = re.compile(r"robinhood|coinbase|binance|bitstamp|kucoin|bybit|kalshi|polymarket|e[*-]?trade|schwab|ibkr|interactive ?brokers|"
                    r"webull|tradestation|metatrader\d?|oanda|brokerages?", re.I)
_ONLINE = re.compile(
    r"\b(?:requests|httpx|aiohttp|urllib3?|websockets?|socketio|socket|axios|undici|grpc|signalr)\b|\bhttp\.client\b|\bfetch\s*\(|"
    r"\bXMLHttpRequest\b|\bHttpClient\b|\bWebClient\b|\breqwest\b|\bnet/http\b|\bhttps?\.(?:request|get)\b|\b(?:curl|wget|iwr|irm|"
    r"invoke-webrequest|invoke-restmethod)\b", re.I)
_SIGNS_IN = re.compile(
    r"api[_-]?(?:key|secret|token)|(?:private|secret|access)[_-]?key|access[_-]?token|refresh[_-]?token|\bbearer\b|\bhmac\b|\bauthorization\b|"
    r"\boauth\d?\b|\bpass(?:word|phrase)\b|\bcredentials?\b|\blog_?in\s*\(", re.I)


@dataclass
class _Signs:
    """What the texts that run together say about money. One that is sure is enough; the others
    need each other, and they may stand in different files."""

    control: bool = False  # orders, limits, live mode, sending money
    brand: bool = False  # a broker, an exchange
    loose: bool = False
    about: bool = False
    topic: bool = False
    online: bool = False
    signs_in: bool = False

    def read(self, text: str) -> None:
        for found in _MONEY.finditer(text):
            word = found.group()
            if _LOOSE.fullmatch(word):
                self.loose = True
            elif _TOPIC.fullmatch(word):
                self.topic = True
            elif _BRAND.fullmatch(word):
                self.brand = True
            else:
                self.control = True
                return
        self.brand = self.brand or _names_a_broker(text)
        self.about = self.about or bool(_ABOUT.search(text))
        self.online = self.online or bool(_ONLINE.search(text))
        self.signs_in = self.signs_in or bool(_SIGNS_IN.search(text))

    @property
    def sure(self) -> bool:
        return self.control or self.brand

    @property
    def together(self) -> bool:
        return self.loose and self.about or self.topic and self.online and self.signs_in


def _signs(text: str) -> _Signs:
    signs = _Signs()
    signs.read(text)
    return signs


def _money_in_code(code: str) -> tuple[bool, _Signs]:
    """Is a program that is about to run about trading or money? And what it says, for ``_scripts``."""
    signs = _signs(code)
    if signs.control or signs.together:
        return True, signs
    if not (signs.brand or signs.topic):
        return False, signs
    if signs.brand and not starts.only_writes(code):
        return True, signs
    # What it starts, loads or sets by a name that says so ("python trading_bot.py", ``import trader``).
    named = [name for pair in starts._IMPORT.findall(code) for name in pair if name]
    runs = bool(starts._STARTERS.search(code) or starts._LOADERS.search(code))
    for text in starts.strings(code):
        ending = os.path.splitext(text.strip())[1].lower()
        if ending in starts.SETTINGS or ending == ".env" or ending in starts.SCRIPTS | starts.OPAQUE and runs or \
                runs and (starts._RUN.search(text) or len(text) < 100):
            named.append(text)
    return any(is_money(text) for text in named), signs


# ---------------------------------------------------------------------------
# Folder changes
# ---------------------------------------------------------------------------

# Text for people: what it says about trading changes nothing. In any other file it may be a setting.
_PROSE = frozenset({".md", ".txt", ".rst", ".csv", ".tsv", ".html", ".htm", ".rtf", ".tex", ".srt", ".vtt", ".log"})
_LOOKS = frozenset({".css", ".scss", ".sass", ".less", ".svg", ".vue", ".svelte", ".astro", ".glsl", ".gd", ".tscn"})  # (how something looks)
_SECRET_FILE = re.compile(
    r"^(?:\.env(?:\.(?!example|sample|template).*)?|\.netrc|\.npmrc|\.pypirc|\.git-credentials|id_(?:rsa|dsa|ecdsa|ed25519)|"
    r"authorized_keys|known_hosts|credentials?(?:\.\w+)?|secrets?(?:\.\w+)?|.*\.(?:pem|pfx|p12|key|kdbx?|keychain(?:-db)?))$", re.I)


def folder(tool: str, paths: Sequence[str], *, whole_folder: bool = False, changed: str = "",
           listed: Sequence[str] = ()) -> str:
    """A change in a shared folder. ``paths``: as the person sees them ("Notes/a.txt"), one, or two
    for a move. ``whole_folder``: it deletes a folder with files in it. ``changed``: the lines that
    come and go."""
    if tool not in ("write_file", "edit_file", "move_file", "delete_file") or not paths:
        return "unknown"
    if is_listed(paths, listed):
        return "listed"
    split = [[part for part in str(path).replace("\\", "/").split("/") if part] for path in paths]
    if any(not parts or ".." in parts for parts in split):
        return "unknown"
    code = tool in ("write_file", "edit_file") and os.path.splitext(split[-1][-1])[1].lower() in starts.SCRIPTS | starts._CODE | _LOOKS | _PROSE
    for path in paths:
        for words in (str(path), str(path).replace("_", " ")):
            if _signs(words).sure if code else is_money(words):
                return "money"
    if tool in ("write_file", "edit_file") and os.path.splitext(split[-1][-1])[1].lower() not in _PROSE:
        # (Code that has a trader or a budget in it changes no trade: starting it is asked about.)
        signs, sets = _signs(changed), os.path.splitext(split[-1][-1])[1].lower() not in starts.SCRIPTS | starts._CODE | _LOOKS
        if signs.sure or signs.together or (sets and is_money(changed)):
            return "money"
        if is_listed([changed], listed):
            return "listed"
    for parts in split:
        folders = [part.lower().rstrip(". ") for part in parts[:-1]]
        if _SECRET_FILE.match(parts[-1].rstrip(". ")) or ".ssh" in folders or ".gnupg" in folders:
            return "secret"
        if any(part in ("startup", "launchagents", "launchdaemons") for part in folders):
            return "system"
    return "delete" if whole_folder else ""


def changed_lines(before: str, after: str) -> str:
    """The lines that are only in one of the two texts (all of them, however long the texts are)."""
    old, new = before.split("\n"), after.split("\n")
    return "\n".join([*(set(old) - set(new)), *(set(new) - set(old))])


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

# Where a program's name stands in a line: at its start, after a separator, in a quoted command, or
# after a word that runs the next one. An optional folder before the name ("/bin/rm").
_AT = (r"(?:^|[\n|;&({\"'`]|\b(?:xargs(?:\s+-\S+)*|exec|then|do|else|call|start|nohup|time|env|command|"
       r"cmd(?:\.exe)?\s+/[ck]|-command|-c)\s)\s*[\"']?(?:[^\s\"']*[/\\])?")


def _starts(names: str) -> re.Pattern[str]:
    return re.compile(_AT + r"(?:" + names + r")", re.I)


_END = r"(?:\.exe)?(?=[\s\"',)]|$)"
_WRITES = (r"(?:>|\b(?:tee|cp|copy|mv|move|xcopy|robocopy|ln|mklink|install|touch|mkdir|md|ren|rename|sed\s+-i\S*|"
           r"(?:set|add|copy|move|new|rename)-(?:content|item)|out-file)\b)")
_PLACES = (r"(?:\\startup\\|\\startup[\"']?(?=\s|$)|launchagents|launchdaemons|[a-z]:\\windows\b|\\program files|/etc/|/usr/(?!local/)|"
           r"/system/|/s?bin/|\.(?:bash|zsh)(?:rc|env|_profile)\b|\.z?profile\b|\$profile\b|%windir%|\$env:windir|\\system32\b)")
_LOCAL = re.compile(r"(?:https?://)?(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(?=[:/\s\"']|$)", re.I)
_URL = re.compile(r"https?://([^\s\"'/]+)", re.I)

# (``curl ... | python -m json.tool``, ``| python -c "import json ..."``: what comes in is data there, no program.)
_READS_DATA = (r"(?!(?<=[n\d.])\s+(?:-m\s+json\.tool\b|-c\s(?![^\n]*\b(?:exec|eval|compile|system|popen|subprocess|pickle|marshal|runpy|"
               r"importlib|__import__|getattr|pty)\b)))")

_RULES: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
    ("secret", (
        re.compile(r"\.ssh\b|\bid_(?:rsa|dsa|ecdsa|ed25519)\b|(?<![\w.])\.env(?!\w|\.(?:example|sample|template)|\s*[\[(.=])\b|\.aws\b|\.gnupg\b|\.netrc\b|"
                   r"\.git-credentials\b|\bcredentials\.(?:json|xml|db)\b|\.(?:pem|pfx|p12|kdbx?)\b|\blogin data\b|"
                   r"\blogin\.keychain|\bcmdkey\b|\bvaultcmd\b|\bsecurity\s+(?:find|dump|export|unlock|delete|add)-|"
                   r"\bget-(?:credential|storedcredential)\b|\bcookies\.sqlite\b|\bprotecteddata\]::unprotect|"
                   r"\bkeyring\.get_password|\$env:\w*(?:key|token|secret|password)\w*|"
                   r"%\w*(?:_key|token|secret|password)\w*%|\$\{?\w*(?:_KEY|TOKEN|SECRET|PASSWORD)\b", re.I),
        re.compile(_AT + r"(?:printenv|env|set)\s*(?:$|[\n|>;&])", re.I),
        re.compile(r"\b(?:gci|dir|ls|get-childitem)\s+env:", re.I))),
    ("fetched", (
        re.compile(r"\b(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod|downloadstring|downloaddata)\b[^\n]*\|\s*"
                   r"(?:sudo\s+)?(?:\S*/)?(?:(?:ba|z|da|k)?sh|python[\d.]*|node|perl|ruby|php|iex|invoke-expression|pwsh|"
                   r"powershell|cmd)\b" + _READS_DATA, re.I),
        re.compile(r"\b(?:(?:ba|z|da|k)?sh|source|eval)\s+(?:-c\s+)?[\"']?(?:<|\$)\(\s*(?:curl|wget)\b", re.I),
        re.compile(r"\b(?:iex|invoke-expression)\b[^\n]*(?:downloadstring|\biwr\b|\birm\b|invoke-webrequest|invoke-restmethod|"
                   r"https?:)", re.I),
        re.compile(_AT + r"(?:mshta|bitsadmin|regsvr32|rundll32)" + _END, re.I),
        re.compile(r"\bcertutil\b[^\n]*-urlcache|\bmsiexec\b[^\n]*https?:", re.I))),
    ("unreadable", (
        re.compile(r"\b(?:powershell|pwsh)\b[^\n]*\s-e(?:nc?|nco\w*)?\s+[\"']?[a-z0-9+/=]{8,}", re.I),
        re.compile(r"\bfrombase64string\b|\bbase64\s+(?:-d|--decode)\b[^\n]*\||\bcertutil\b[^\n]*-decode|\bxxd\s+-r\b", re.I),
        re.compile(_AT + r"(?:iex|invoke-expression)" + _END + r"|" + _AT + r"eval\s+[\"']?\$\{?\w", re.I))),
    ("delete", (
        re.compile(_AT + r"(?:rm|rmdir|rd|del|erase|unlink|shred|srm|remove-item|ri|rimraf|truncate|clear-content|"
                   r"clear-recyclebin)" + _END, re.I),
        re.compile(r"\bfind\b[^\n]*\s-(?:delete\b|exec\w*\s+(?:\S*/)?rm\b)|\brobocopy\b[^\n]*\s/(?:mir|purge|move?)\b|"
                   r"\brsync\b[^\n]*\s--(?:del\b|delete|remove-source)", re.I),
        re.compile(r"\bgit\b[^\n;&|]*\s(?:clean\b(?![^\n;&|]*\s(?:-\w*n|--dry-run))|reset\s[^\n;&|]*--hard|"
                   r"checkout\s+(?:\S+\s+)?(?:--\s|\.(?:\s|$))|restore\b(?![^\n;&|]*--staged)|branch\s+(?:-d\b|--delete)|"
                   r"stash\s+(?:drop|clear)|filter-branch|filter-repo|push\b[^\n;&|]*\s(?:--force\S*|-f\b|--delete|--mirror))", re.I),
        re.compile(r"\bdocker\b[^\n;&|]*\s(?:rm|rmi|prune|down\s[^\n;&|]*(?:-v\b|--volumes))\b|\b(?:kubectl|helm)\s+(?:delete|uninstall)\b|"
                   r"\bterraform\s+destroy\b|\b(?:tmutil|vssadmin|wbadmin)\s+delete", re.I),
        re.compile(r"\bdrop\s+(?:table|database|schema|collection)\b|\bdelete\s+from\s+\w|\btruncate\s+table\b", re.I),
        re.compile(r"\baws\b[^\n;&|]*\s(?:rm|rb|delete-\S+|terminate-\S+)(?=\s|$)|\b(?:gcloud|gsutil|az|rclone|doctl|heroku|flyctl|fly|"
                   r"vercel|netlify|wrangler|supabase|railway)\b[^\n;&|]*\s(?:rm|rb|delete|deletefile|destroy|purge|remove)(?=\s|$)", re.I),
        re.compile(r"\]::delete\(|\bfs(?:\.promises)?\.(?:rm|unlink|rmdir)(?:sync)?\b|\b(?:rm|unlink|rmdir)sync\(|\brmtree\b|\bfileutils\.rm|"
                   r"\bfile\.(?:delete|unlink)\b", re.I),
        # ("> file" with nothing before it empties the file.)
        re.compile(r"(?:^|[\n;&|])[ \t]*(?::|true|\$null|cat\s+/dev/null|type\s+nul)?[ \t]*>[ \t]*(?![>&]|/dev/null|nul\b|\$null)\S", re.I))),
    ("system", (
        re.compile(_AT + r"(?:sudo|su|doas|runas|gsudo|diskpart|fdisk|parted|mkfs\S*|shutdown|reboot|halt|poweroff|logoff|"
                   r"restart-computer|stop-computer|bcdedit|regedit|takeown|chown|csrutil|spctl|nvram|visudo|passwd|useradd|usermod|"
                   r"userdel|groupadd|iptables|ufw|pfctl|setx|dscl|tccutil|bootrec|manage-bde)" + _END, re.I),
        re.compile(_AT + r"format\s+[a-z]:", re.I),
        re.compile(r"\bdd\b[^\n]*\bof=|\bdiskutil\s+(?!list|info)\w|\bfsutil\s+\w+\s+(?:set|delete)|\bcipher\s+/w", re.I),
        re.compile(r"\breg(?:\.exe)?\s+(?:add|delete|import|restore|load|copy)\b|\bschtasks\b[^\n]*\s/(?:create|delete|change|run|end)\b|"
                   r"\bcrontab\s+(?!-l\b)|\blaunchctl\s+(?!list|print|help)\w|\bsystemctl\s+(?!status|list|show|is-)(?:--\S+\s+)*\w|"
                   r"\bsc(?:\.exe)?\s+(?:create|delete|config|stop|start)\b|\bnet(?:\.exe)?\s+(?:user|localgroup|share|stop|start|accounts)\b(?=[ \t]+[^\s|;&>])|"
                   r"\bnetsh\s+(?![^\n]*\bshow\b)|\bicacls\b[^\n]*\s/|\bchmod\s+(?:-\w*r|[^\n]*(?:777|\+s))|\bpmset\s+(?!-g)|"
                   r"\bdefaults\s+(?:write|delete)\b|\bscutil\s+--set|\bnetworksetup\s+-set|\bwmic\b[^\n]*\b(?:call|delete|create)\b|"
                   r"\b(?:winget|choco|brew|apt|apt-get|dnf|scoop)\b[^\n;&|]*\s(?:uninstall|remove|purge)\b", re.I),
        re.compile(r"\b(?:set|new|remove|enable|disable|register|unregister|start|stop|restart|add|suspend|resume)-(?:service|"
                   r"scheduledtask|netfirewall\w*|localuser|localgroup\w*|mppreference|smbshare|executionpolicy|bitlocker\w*|"
                   r"windowsoptionalfeature|netadapter\w*|partition|volume|disk)\b|\b(?:clear|initialize|format)-(?:disk|volume)\b|"
                   r"-verb\s+[\"']?runas\b|\b(?:set|new|remove|rename)-item(?:property)?\b[^\n]*\bhk(?:lm|cu|cr|ey_)|"
                   r"\bwinreg\.(?:setvalue|createkey|deletekey|deletevalue)", re.I),
        re.compile(r"\btailscale(?:\.exe)?\s+(?:up|down|set|login|logout|switch)\b|"
                   r"\bgit\s+config\s+--(?:global|system)\s+(?!-)\S+\s+\S", re.I),
        re.compile(_WRITES + r"[^\n;&|]*" + _PLACES, re.I))),
    ("stops", (
        re.compile(_AT + r"(?:taskkill|tskill|pkill|killall|stop-process|spps)" + _END, re.I),
        re.compile(_AT + r"kill\s+(?:-|\d|\$|%|\()|\bos\.kill(?:pg)?\(|\bprocess\.kill\(", re.I),
        re.compile(r"\bpm2\s+(?:stop|delete|del|kill)\b|\bdocker\b[^\n;&|]*\s(?:stop|kill)\b", re.I))),
    ("sends", (
        re.compile(r"\bwget\b[^\n]*\s--(?:post-|body-|method[= ](?!get|head))", re.I),
        re.compile(_AT + r"(?:scp|sftp|ftp|tftp|rclone|croc|wormhole|nc|ncat|netcat|telnet|sendmail|mailx?|mutt|msmtp|"
                   r"send-mailmessage)" + _END, re.I),
        re.compile(r"\brsync\b[^\n]*\s(?:[\w.-]+@)?[\w.-]{2,}:(?![\\/]{2}|\\)", re.I),
        re.compile(r"\bgit\b[^\n;&|]*\s(?:push|send-email)\b|\bgh\s+(?:pr|issue|release|repo|gist|workflow|run|secret|variable|label)\s+"
                   r"(?!view|list|status|diff|checkout|clone|download|watch|checks)\w|\bgh\s+api\b[^\n]*\s(?:-x|-f|--method|--field|--raw-field|--input)\b", re.I),
        re.compile(r"\b(?:npm|yarn|pnpm|cargo|poetry|uv|gem|flit|hatch)\s+publish\b|\btwine\s+upload\b|\bgem\s+push\b|"
                   r"\bdocker\s+(?:image\s+)?push\b|\baws\s+s3\s+(?:cp|sync|mv)\b|\bgsutil\s+(?:cp|rsync|mv)\b|"
                   r"\b(?:vercel|netlify|firebase|fly|flyctl|wrangler|heroku|kubectl|terraform)\s+[^\n;&|]*\b(?:deploy|apply|release|publish)\b|"
                   r"\btailscale\s+(?:funnel|serve|file)\b", re.I),
        re.compile(_AT + r"(?:ngrok|cloudflared|localtunnel|lt)" + _END, re.I),
        re.compile(r"\bstart-bitstransfer\b[^\n;|]*\s-transfertype\s+[\"']?upload|\bopenssl\s+s_client\b|"
                   r"\baz\b[^\n;&|]*\s(?:upload|upload-batch|import|sync)(?=\s|$)|\bgcloud\s+storage\s+(?:cp|mv|rsync)\b|"
                   r"\baws\s+s3api\s+(?:put|copy|upload)-", re.I),
        re.compile(r"\bdiscord(?:app)?\.com/api/webhooks|\bhooks\.slack\.com|\bapi\.telegram\.org", re.I))),
    ("remote", (
        re.compile(_AT + r"(?:ssh|psexec(?:64)?|winrs|mosh|enter-pssession|new-pssession)" + _END, re.I),
        re.compile(r"\binvoke-command\b[^\n]*-computername", re.I))),
    ("oracle", (
        re.compile(r"/api/(?:approvals|settings)\b|\bapprovalmode\b|\balwaysask\b|\boracle[/\\][^\n\"']*config\.json|:8484\b(?!/v1/)|"
                   r"[/\\]oracle(?:\.exe)?[\"']?\s+--\w", re.I),)),
    ("controls", (
        re.compile(r"\b(?:xdotool|ydotool|cliclick|autohotkey\w*|sendkeys|pyautogui|pynput|sendinput|nircmd)\b", re.I),)),
)

# A program's name put together from pieces, and then run.
_COMPUTED = re.compile(r"(?:^|[\n;|{(=])\s*&\s*(?:\$|\()", re.I)
_PIECES = re.compile(r"[\"']\s*\+\s*[\"'(\[$]|\[char\b|\s-join\b|[\"']\s*-f\s|\s-replace\b", re.I)
_INLINE_PYTHON = re.compile(r"\b(?:python[\d.]*|py)(?:\.exe)?[\"']?\s+(?:-\S+\s+)*(?:-c\b|-\s*<<|<<)", re.I)

_CURL = re.compile(r"\bcurl(?:\.exe)?\b([^\n;|]*)", re.I)
# (Case counts: -d sends, -D doesn't.)
_CURL_SENDS = re.compile(r"\s(?:-[a-zA-Z]*[dFT](?=[\s\"'@={]|$)|-[a-zA-Z]*X\s*[\"']?(?!GET\b|HEAD\b|OPTIONS\b)[A-Za-z]|"
                         r"--(?:data|form|json|upload-file|url-query)\b|--request[ =][\"']?(?!GET\b|HEAD\b|OPTIONS\b)[A-Za-z])")
_IWR = re.compile(r"\b(?:iwr|irm|invoke-webrequest|invoke-restmethod)\b([^\n;|]*)", re.I)
_IWR_SENDS = re.compile(r"\s-(?:method\s+[\"']?(?!get\b|head\b)\w|infile\b|body\b|form\b)", re.I)
# The other ways to a web address that send: .NET's own, httpie (``http POST ...``, ``http ... < file``), and a
# connection the shell opens itself.
_NET_SENDS = re.compile(r"\.(?:upload(?:file|data|string|values)(?:async|taskasync)?|(?:post|put|patch)(?:async|asjsonasync))\(([^\n]*)", re.I)
_HTTPIE = re.compile(_AT + r"(?:https?|xhs?)\s([^\n;|&]*)", re.I)
_HTTPIE_SENDS = re.compile(r"(?:^|\s)(?:post|put|patch|delete)\s|<|\s[\w.-]+(?::?=|@)|(?:^|\s)@", re.I)
_DEV_TCP = re.compile(r"/dev/(?:tcp|udp)/([^/\s\"']+)", re.I)
# What a file holds, or a command prints, as a part of a web address: ``.../?d=$(base64 notes.txt)``.
_IN_ADDRESS = re.compile(r"https?://([^\s\"'/]*)[^\s\"']*(?:\$\(|`)\s*(?:cat|base64|head|tail|type|gc|get-content|xxd|od|gzip|tar|jq|sed|awk|"
                         r"grep|openssl|python[\d.]*|\[convert\]|\[io\.file\])", re.I)
# JavaScript: ``fetch("https://...", {method: "POST", ...})``, axios, and node's own request.
_JS_SENDS = re.compile(r"\bfetch\(\s*[\"'`](https?://[^\s\"'`]*)[\"'`][^;]{0,400}?\bmethod\s*:\s*[\"'`](?!get|head)\w|"
                       r"\baxios\.(?:post|put|patch|delete)\(\s*[\"'`](https?://[^\s\"'`]*)|"
                       r"\brequest\(\s*[\"'`](https?://[^\s\"'`]*)[\"'`][^;]{0,400}?\bmethod\s*:\s*[\"'`](?!get|head)\w", re.I)
_SAVED = re.compile(r"\s(?:-o|--output|-outfile|-O)[ =]+[\"']?([^\s\"';&|]+)", re.I)

_REBUILT = re.compile(r"\b(?:rm|rimraf)\s+(?:-\w+\s+)*(?:[\"']?(?:\./)?(?:node_modules|__pycache__|\.pytest_cache|\.mypy_cache|"
                      r"\.ruff_cache|\.next)/?[\"']?(?:\s+|(?=[;&|\n]|$)))+(?=[;&|\n]|$)", re.I)

# Commands of git that only show something, as those in ``starts.LOOKS`` do. A line of nothing but these is
# ordinary wherever it runs.
_GIT_LOOKS = frozenset({"status", "log", "diff", "show", "rev-parse", "ls-files", "blame", "describe", "shortlog"})


def only_looks(command: str) -> bool:
    """Does a command only show something, here or on another computer?"""
    rest = starts.only_looks_there(command)
    return _only_looks(command if rest is None else rest)


def _only_looks(command: str) -> bool:
    if re.search(r"[>`{(!]|\$\(|-urlcache|-decode|-encode|--pre\b", command):
        return False
    for part in re.split(r"[\n;|&]+", command):
        words = part.split()
        if not words:
            continue
        name = re.sub(r"\.exe$", "", words[0].strip("\"'").lower())
        if name == "git" and len(words) > 1 and words[1].lower() in _GIT_LOOKS and "--output" not in part:
            continue
        if name not in starts.LOOKS or (name == "sort" and re.search(r"\s-\w*o", part)):
            return False
    return True


def _stays_here(text: str) -> bool:
    """A request to a server on this computer goes nowhere; Oracle's own is another rule."""
    return bool(_LOCAL.search(text)) and all(_LOCAL.match(host) for host in _URL.findall(text))


def _js_sends(code: str) -> bool:
    return any(not _stays_here(next(filter(None, found.groups()), "")) for found in _JS_SENDS.finditer(code))


def _sends_to_the_web(command: str) -> bool:
    for pattern, sends in ((_CURL, _CURL_SENDS), (_IWR, _IWR_SENDS), (_HTTPIE, _HTTPIE_SENDS), (_NET_SENDS, None)):
        for found in pattern.finditer(command):
            if (sends is None or sends.search(found.group(1))) and not _stays_here(found.group(1)):
                return True
    return (any(not _LOCAL.fullmatch(found.group(1)) for found in _DEV_TCP.finditer(command)) or
            any(not _LOCAL.match(found.group(1)) for found in _IN_ADDRESS.finditer(command)) or _js_sends(command))


def _runs_a_download(command: str) -> bool:
    for found in _SAVED.finditer(command):
        name = re.split(r"[/\\]", found.group(1))[-1]
        ending = os.path.splitext(name)[1].lower()
        if len(name) > 1 and (not ending or ending in _RUNNABLE) and name in command[found.end():]:
            return True
    return False


_RUNNABLE = frozenset({".exe", ".msi", ".bat", ".cmd", ".ps1", ".sh", ".py", ".js", ".vbs", ".jar", ".command", ".pkg", ".run"})


def _shell(text: str) -> str:
    """The risk of shell text (a command, or a shell script), money aside."""
    text = _REBUILT.sub("true", starts.MESSAGE.sub(r"\1''", text))
    # A caret, a backtick or quotes in the middle of a word are ways to write the same command.
    plain = re.sub(r"(?<=\w)(?:[\^`]|\"\"|'')(?=\w)", "", text)
    for risk, patterns in _RULES:
        if risk == "remote" and (rest := starts.only_looks_there(text)) is not None:
            text = plain = rest
        if any(p.search(text) or p.search(plain) for p in patterns):
            return risk
        if risk == "fetched" and _runs_a_download(text):
            return risk
        if risk == "unreadable" and _COMPUTED.search(text) and _PIECES.search(text):
            return risk
        if risk == "stops" and _sends_to_the_web(text):
            return "sends"
    if _INLINE_PYTHON.search(text):
        return next((risk for risk, pattern in _PYTHON_RULES if pattern.search(text)), "")
    return ""


# -- the scripts a command starts -------------------------------------------------------------

# A program inside the line: ``python -c "..."``, ``python - <<EOF ...`` and ``@'...'@ | python -``.
_PY = r"\b(?:python[\d.]*w?|py|pyw)(?:\.exe)?\b"
_INLINE = re.compile(_PY + r"[\"']?(?:\s+-[A-Za-bd-z]\w*)*\s+-\w*c\s+(?:\"((?:[^\"\\]|\\.)*)\"|'([^']*)')", re.I)
_HEREDOC = re.compile(_PY + r"[^\n<]*<<-?\s*[\"']?(\w+)[\"']?[^\n]*\n(.*?)\n\s*\1\b", re.I | re.S)
_HERE_STRING = re.compile(r"@([\"'])\n(.*?)\n\1@\s*\|\s*(?:&\s*)?[\"']?[^\n|]*?" + _PY, re.I | re.S)


def _inline(text: str) -> list[str]:
    return [a.replace('\\"', '"') or b for a, b in _INLINE.findall(text)] + \
        [code for pattern in (_HEREDOC, _HERE_STRING) for _mark, code in pattern.findall(text)]


_SPLIT_UP = re.compile(r"[\"'^`+\\]")


def _starts_listed(found: starts.Found, before: Sequence[str], listed: Sequence[str]) -> bool:
    """Does this script start something on the person's list by a name alone (``start example``)? The word in a
    comment, a printed text or the path of a file that is only read is no start. ``before``: the lines and
    scripts that lead here, which say what they run of a package.json or a Makefile."""
    text, name, ending = found.text, found.path.name.lower(), found.path.suffix.lower()
    if not is_listed([text, _SPLIT_UP.sub("", text)], listed):
        return False
    if name == "package.json":
        return any(is_listed(startnames.of_package(text, line), listed) for line in before)
    if name in ("makefile", "gnumakefile"):
        return any(is_listed(startnames.of_makefile(text, line), listed) for line in before)
    if ending in starts.SETTINGS | starts.OPAQUE | starts.LINKS:
        return False
    kind = ending if ending in starts.SCRIPTS else starts._kind(found.path)
    return is_listed(startnames.names(text, kind or ".sh"), listed)


def _scripts(text: str, folder_: str, listed: Sequence[str], *, python: bool = False, signs: _Signs | None = None,
             words: bool = False) -> str:
    """The risk of what ``text`` starts (``oracle.starts``). A script it names counts in full; what
    that one imports, settings, and what lies with a program that can't be read, only for money and
    the person's list (nearly every program deletes a file). ``signs``: what the text itself says.
    ``words``: a listed name in a script counts, too, not only in where it lies."""
    risk, hidden, here = "", False, os.path.abspath(folder_ or ".")
    signs = signs or _Signs()
    before = [text]
    for found in starts.walk(text, folder_, python=python, names=_BROKERS):
        if found.hidden:
            hidden = True
            continue
        name = found.path.name
        signs.about = signs.about or bool(_ABOUT.search(name))
        if found.near:  # (it is only in the same project: a word in it proves nothing, a broker does)
            if _names_a_broker(found.text) or _names_a_broker(name):
                return "money"
            continue
        # (Where the line itself is started was looked at already: ``command``.)
        where = os.path.relpath(found.path, here) if found.path.is_relative_to(here) else str(found.path)
        if is_listed([where, found.text] if words or found.path.suffix.lower() in starts.LINKS else [where], listed):
            return "listed"
        if listed:
            try:
                if _starts_listed(found, before, listed):
                    return "listed"
            except TimeoutError:  # (the word is in it, and it can't be read in time)
                hidden = True
            if found.path.suffix.lower() in starts.SHELL or found.path.name == "package.json":
                before.append(found.text)
        one = _signs(found.text)
        # (Of a file that is only imported or lies beside, "trader.py" is a subject. What is started is named after what it does.)
        if one.sure or any(is_money(words) if found.full else _signs(words).sure for words in (where, where.replace("_", " "))):
            return "money"
        signs.read(found.text)
        if not found.full or risk:
            continue
        ending = found.path.suffix.lower()
        if ending in starts.PYTHON:
            risk = _python(found.text)
        elif ending in starts.SHELL:
            risk = _shell(found.text)
        elif ending in starts.OTHER:
            risk = "delete" if _NODE_RISK.search(found.text) else "sends" if _js_sends(found.text) else ""
    signs.about = signs.about or bool(_ABOUT.search(text) or _ABOUT.search(here))
    if signs.together:
        return "money"
    return "hidden" if hidden else risk


def _money_in_line(text: str) -> bool:
    """Is a command about trading or money? What it says in a commit's message starts nothing, and a
    file that it writes and a program inside it are looked at as what they are."""
    line, written = starts._without_files(starts.MESSAGE.sub(r"\1''", text))
    for code in _inline(text):
        line = line.replace(code, " ").replace(code.replace('"', '\\"'), " ")
    signs = [_signs(body) for _name, body in written if body not in _inline(text)]
    return is_money(line) or any(one.sure or one.together for one in signs)


def command(text: str, folder_: str = "", *, listed: Sequence[str] = (), read: bool = True) -> str:
    """A command in the terminal. ``folder_``: where it runs. ``read``: look into what it starts, which
    only the machine that runs it can."""
    if _only_looks(text):
        return "secret" if any(p.search(text) for p in _RULES[0][1]) else ""
    if is_listed([text, folder_], listed):
        return "listed"
    if _money_in_line(text) or is_money(folder_):
        return "money"
    inside = ""
    for code in _inline(text):
        inside = inside or program(code, folder_, listed=listed, read=read)
    if read and inside not in ALWAYS:
        started = _scripts(text, folder_, listed)
        inside = started if started in ALWAYS else inside or started
    return inside if inside in ALWAYS else _shell(without_rewrites(text)) or inside


def opening(path: str, *, listed: Sequence[str] = ()) -> str:
    """A program opened by its name, from the Start menu or the Applications folder. It is installed:
    that nobody can look into it is nothing odd there."""
    risk = _scripts(f'"{path}"', "", listed) if path else ""
    return risk if risk in ("money", "listed") else ""


# What a click in Explorer, the Finder, a menu, the taskbar or the Dock may open without starting anything.
_DOCUMENTS = frozenset({
    ".txt", ".md", ".rtf", ".pdf", ".log", ".csv", ".tsv", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub", ".png", ".jpg",
    ".jpeg", ".gif", ".bmp", ".webp", ".heic", ".tif", ".tiff", ".mp3", ".wav", ".flac", ".m4a", ".ogg", ".mp4", ".mkv", ".mov", ".avi",
    ".webm", ".zip"})
_MENU_PLAIN = frozenset({
    "copy", "cut", "paste", "undo", "redo", "rename", "properties", "refresh", "select all", "view", "sort by", "group by", "new",
    "new folder", "folder", "text document", "show more options", "more options", "expand group", "collapse group", "copy as path",
    "get info", "duplicate", "make alias", "quick look", "clean up", "clean up by", "show view options", "tags...", "compress",
    "large icons", "medium icons", "small icons", "extra large icons", "list", "details", "tiles", "name", "size", "date modified"})


# Scripts that ``oracle.starts`` follows best, judged as in a command. (What a script only works out while it runs, such as
# a program named in its arguments, isn't found.)
_FOLLOWED = frozenset({".py", ".bat", ".cmd", ".ps1", ".sh", ".command"})
# Folders that are programs or installers (macOS shows them as one file).
_BUNDLES = frozenset({".app", ".workflow", ".mpkg", ".pkg", ".prefpane", ".action", ".saver", ".bundle", ".plugin", ".kext", ".scptd",
                      ".service", ".xpc", ".appex", ".component", ".framework", ".qlgenerator", ".mdimporter", ".wdgt"})


def _app_folders() -> tuple[str, ...]:
    return ("/Applications/", "/System/Applications/", "/System/Library/", "/System/Cryptexes/", os.path.realpath(os.path.expanduser("~/Applications")) + os.sep)


def _opens(path: str, installed: Collection[str], listed: Sequence[str]) -> str:
    """What opening this file starts. ``installed``: the programs of the Start menu."""
    real = os.path.realpath(path)  # (a link is what it leads to)
    if is_listed([path, real], listed):
        return "listed"
    if is_money(path) or is_money(real):
        return "money"
    ending = os.path.splitext(real)[1].lower()
    if os.path.isdir(real):
        if ending == ".app" and real.startswith(_app_folders()):
            return opening(real, listed=listed)
        return "hidden" if ending in _BUNDLES or os.path.isdir(os.path.join(real, "Contents")) else ""
    if not os.path.isfile(real):
        return "hidden"
    if ending == ".lnk":
        risk = _scripts(f'"{real}"', "", listed)
        if risk in ("money", "listed"):
            return risk
        try:
            shortcut = read_shortcut(Path(real).read_bytes()) if os.path.getsize(real) <= 1_000_000 else None
        except OSError:
            shortcut = None
        if shortcut is None or not shortcut.target or shortcut.target.lower().endswith(".lnk"):
            return "hidden"
        there = _opens(shortcut.target, installed, listed)
        return there or ("hidden" if shortcut.arguments.strip() else "")
    known = {os.path.normcase(p) for p in installed}
    if os.path.normcase(path) in known or os.path.normcase(real) in known:
        return opening(real, listed=listed)
    if ending in _DOCUMENTS:
        return ""
    risk = _scripts(f'"{real}"', "", listed, words=ending in _FOLLOWED)
    if risk in ("money", "listed") or ending not in _FOLLOWED:
        return risk if risk in ("money", "listed") else "hidden"
    # (What it starts by a bare name, "start example", leads to no file: its own words count too.)
    said = _words_of(real)
    return "hidden" if said is None else "listed" if is_listed([said], listed) else risk


def _words_of(path: str) -> str | None:
    """The text of a script, None when it can't be read whole."""
    try:
        with open(path, "rb") as f:
            raw = f.read(1_000_001)
    except OSError:
        return None
    if len(raw) > 1_000_000:
        return None
    return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "replace").replace("\0", "")


def under_pointer(name: str, paths: Sequence[str], *, menu: bool = False, switches: bool = False, installed: Collection[str] = (),
                  listed: Sequence[str] = ()) -> str:
    """What a click there would open. ``name``: as it is shown; ``paths``: every file it may stand for (none:
    it can't be told). ``menu``: a menu's entry. ``switches``: only brings a window to the front that is
    already open. ``installed``: the programs of the Start menu. Everything that can't be told is "hidden"."""
    name = " ".join(str(name or "").split())
    if is_listed([name, *paths], listed):
        return "listed"
    if _money_seen(name) or any(is_money(p) for p in paths):
        return "money"
    if switches and name:
        return ""
    if menu:
        entry = re.sub(r"\s*\([^)]*\)$|\t.*$|&", "", name).strip().lower().replace("\u2026", "...")
        return "" if entry in _MENU_PLAIN else "delete" if entry in ("delete", "move to trash", "move to bin") else "hidden"
    found = [_opens(path, installed, listed) for path in paths] or ["hidden"]
    return next((risk for risk in ("listed", "money", "hidden", *found) if risk in found and risk), "")


def command_elsewhere(text: str) -> str:
    """A command for a machine that doesn't say itself what is risky about it (an Oracle before 3.8):
    what it starts there can't be seen from here."""
    return command(text, read=False) or ("" if _only_looks(text) else "hidden")


# ---------------------------------------------------------------------------
# Programs
# ---------------------------------------------------------------------------

_NODE_RISK = re.compile(r"\bfs(?:\.promises)?\.(?:rm|unlink|rmdir)(?:Sync)?\(|\b(?:rm|unlink|rmdir)Sync\(|\brimraf\b")
_PYTHON_RULES = (
    ("secret", re.compile(r"\bkeyring\b|\.ssh\b|\bid_(?:rsa|ed25519)\b|[\"'/\\]\.env[\"']|\bos\.environ(?:\.(?:items|copy|keys)\b|\)|\s*$)|"
                          r"\bdict\(os\.environ|login data|win32crypt|CryptUnprotectData", re.I | re.M)),
    ("unreadable", re.compile(r"\b(?:exec|eval)\s*\(\s*(?:base64|zlib|codecs|bytes|marshal|b64decode|requests|urllib|urlopen)|"
                              r"\bmarshal\.loads")),
    ("delete", re.compile(r"\brmtree\b|\bos\.(?:remove|unlink|rmdir|removedirs|truncate)\b|\.unlink\(|\.rmdir\(|"
                          r"\bfrom\s+os\s+import\s+[^\n]*\b(?:remove|unlink|rmdir)\b|\bdrop\s+table\b|\bdelete\s+from\s+\w", re.I)),
    ("system", re.compile(r"\bwinreg\.(?:SetValue|CreateKey|DeleteKey|DeleteValue)|\bctypes\.windll\b[^\n]*(?:ExitWindows|ShellExecute)")),
    ("stops", re.compile(r"\bos\.kill(?:pg)?\(|\bpsutil\b[\s\S]*\.(?:kill|terminate)\(")),
    ("controls", re.compile(r"\bpyautogui\b|\bpynput\b|\bSendInput\b")),
    ("sends", re.compile(r"\bsmtplib\b|\bftplib\b|\bparamiko\b|\btelnetlib\b|discord(?:app)?\.com/api/webhooks|hooks\.slack\.com")),
)
_POSTS = re.compile(r"\b(?:requests|httpx|session|client|aiohttp)\.(?:post|put|patch|delete)\(([^\n]*)|\bmethod\s*=\s*[\"'](?:POST|PUT|PATCH|DELETE)")
_STARTS_PROGRAMS = re.compile(r"\bsubprocess\b|\bfrom\s+os\s+import\s[^\n]*\b(?:system|popen|exec\w*|spawn\w*|startfile)\b|\bos\.(?:system|popen|exec\w*|spawn\w*|startfile)\b|\bpty\.spawn\b|\bcreate_subprocess")


# Python's own library, which every program has: urllib with something to send, http.client, a socket.
_OWN_SENDS = re.compile(r"\burlopen\b|\bRequest\(|\.request\(|\.putrequest\(|\.sendto\(|\.connect(?:_ex)?\(|\bcreate_connection\(")
_CHANGES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _own_library_sends(code: str) -> bool:
    if not _OWN_SENDS.search(code):
        return False
    try:
        nodes = list(ast.walk(ast.parse(code)))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return bool(re.search(r"\bdata\s*=\s*(?!None\b)|\.request\(\s*[\"'](?:POST|PUT|PATCH|DELETE)|\.send(?:all|to|file)?\(", code)) \
            and not _stays_here(code)
    calls = [(n, n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")) for n in nodes if isinstance(n, ast.Call)]
    # (The address may stand in a line of its own: every one the program names counts.)
    hosts = [host for node, name in calls for host in _hosts(node, name)]
    here = _stays_here(" ".join([code, *hosts])) and all(_LOCAL.match(host) for host in hosts)
    web = "urllib" in code
    talks = "socket" in code and any(isinstance(n, ast.Attribute) and n.attr in ("send", "sendall", "sendfile", "sendmsg", "makefile") for n in nodes)
    for node, name in calls:
        if name in ("urlopen", "Request"):
            body = next((k.value for k in node.keywords if k.arg == "data"), node.args[1] if len(node.args) > 1 else None)
            sends = body is not None and not (isinstance(body, ast.Constant) and body.value is None)
            # (or what a file holds, as a part of the address)
            sends = web and (sends or any(isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("open", "read_text", "read_bytes")
                                          for a in node.args[:1] for n in ast.walk(a)))
        elif name in ("request", "putrequest"):
            first = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else None
            sends = isinstance(first, str) and first.upper() in _CHANGES
        else:  # (a database's connect is none of these)
            sends = name == "sendto" or (talks and (name == "create_connection" or name in ("connect", "connect_ex") and _names_a_place(node)))
        if sends and not here:
            return True
    return False


def _names_a_place(node: ast.Call) -> bool:
    """``s.connect((host, port))``, or an address from somewhere else; not ``sqlite3.connect("a.db")``."""
    return bool(node.args) and isinstance(node.args[0], (ast.Tuple, ast.Name, ast.Attribute)) and \
        getattr(getattr(node.func, "value", None), "id", "") not in ("sqlite3", "duckdb", "psycopg", "psycopg2", "pymysql")


def _hosts(node: ast.Call, name: str) -> list[str]:
    """The computers a call names without ``https://`` in front."""
    if name in ("HTTPConnection", "HTTPSConnection"):
        found = node.args[:1]
    elif name in ("connect", "connect_ex", "create_connection", "sendto"):
        found = [arg.elts[0] for arg in node.args if isinstance(arg, ast.Tuple) and len(arg.elts) == 2]
    else:
        return []
    return [n.value for n in found if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _python(code: str) -> str:
    """The risk of a Python program, money aside."""
    for risk, pattern in _PYTHON_RULES:
        if pattern.search(code):
            return risk
    for found in _POSTS.finditer(code):
        # (The address may stand in a line of its own.)
        if not _LOCAL.search(found.group(1) or "") and not (_URL.search(code) and _stays_here(code)):
            return "sends"
    if _own_library_sends(code):
        return "sends"
    if _STARTS_PROGRAMS.search(code):
        return _shell("\n".join(starts.strings(code)))
    return ""


def program(code: str, folder_: str = "", *, listed: Sequence[str] = (), read: bool = True) -> str:
    """A program for ``run_python``. A plain calculation is ordinary whatever it is about: it
    touches nothing. ``read``: as for ``command``."""
    if is_calculation(code):
        return ""
    if is_listed([code], listed):
        return "listed"
    money, signs = _money_in_code(code)
    if money:
        return "money"
    inside = _scripts(code, folder_, listed, python=True, signs=signs) if read else ""
    return inside if inside in ALWAYS else _python(code) or inside


# A calculation: only these modules and built-in functions, read from the program's syntax tree.

MODULES = frozenset({"math", "cmath", "statistics", "datetime", "random", "json", "re", "itertools", "collections",
                     "decimal", "fractions", "textwrap", "heapq", "bisect", "calendar"})
_BUILTINS = frozenset({
    "abs", "all", "any", "ascii", "bin", "bool", "bytearray", "bytes", "chr", "complex", "dict", "divmod",
    "enumerate", "filter", "float", "format", "frozenset", "hash", "hex", "int", "isinstance", "issubclass", "iter",
    "len", "list", "map", "max", "min", "next", "object", "oct", "ord", "pow", "print", "property", "range", "repr",
    "reversed", "round", "set", "slice", "sorted", "staticmethod", "classmethod", "str", "sum", "super", "tuple", "zip",
    "NotImplemented", "Ellipsis"})
# Attributes with the name of a module lead from a module that is allowed to one that isn't
# (``statistics.sys``). These few are ordinary methods and types.
_MODULE_NAMES = frozenset(getattr(sys, "stdlib_module_names", ())) - MODULES - {"copy", "time", "string", "select"}
_REACHING = re.compile(r"^(?:_.*|(?:gi|cr|ag|f|tb|co)_.*|mro|with_traceback|main|attrgetter|methodcaller|itemgetter|"
                       r"error_perm|different_locale)$")
_STRING_NAME = re.compile(r"__\w|\b(?:gi|cr|ag)_frame\b")


def _bad_builtin(name: str) -> bool:
    if name in _BUILTINS:
        return False
    found = getattr(builtins, name, None)
    if isinstance(found, type) and issubclass(found, BaseException):
        return False
    return found is not None or name in ("exit", "quit", "copyright", "credits", "license", "help")


def is_calculation(code: str) -> bool:
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    return all(_plain(node) for node in ast.walk(tree))


def _plain(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return all(alias.name in MODULES for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        return node.level == 0 and node.module in MODULES and all(_plain_name(alias.name) for alias in node.names)
    if isinstance(node, ast.Name):
        # (an underscore alone is the usual name for a value nobody needs)
        return not node.id.strip("_") if set(node.id) == {"_"} else \
            not node.id.startswith("__") and not _bad_builtin(node.id)
    if isinstance(node, ast.Attribute):
        return _plain_name(node.attr)
    if isinstance(node, ast.MatchClass):  # ``case object(__class__=x)`` reads an attribute too
        return all(_plain_name(name) for name in node.kwd_attrs)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):  # ("{0.__class__}".format(x))
        return not _STRING_NAME.search(node.value)
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return not node.name.startswith("__") or node.name in ("__init__", "__repr__", "__str__", "__eq__", "__lt__",
                                                               "__add__", "__hash__", "__len__", "__iter__")
    return True


def _plain_name(name: str) -> bool:
    return name != "*" and not _REACHING.match(name) and name not in _MODULE_NAMES


# ---------------------------------------------------------------------------
# The screen
# ---------------------------------------------------------------------------


# What only counts in a window (a program or a text may well have these words): programs and sites for
# money, a share with its ticker, the page before an order goes out.
_MONEY_SEEN = re.compile(
    r"(?<![a-z])(?:trading ?view|think ?or ?swim|ninja ?trader|fidelity|vanguard|moomoo|futu|tiger brokers|merrill|"
    r"etoro|plus500|trading ?212|saxo|ameritrade|tastytrade|tradier|questrade|wealthsimple|public\.com|m1 finance|acorns|"
    r"sofi|betterment|wealthfront|stockcharts|meta ?mask|phantom wallet|rabby|exodus wallet|ledger live|trezor|uniswap|pancakeswap|raydium|"
    r"jupiter exchange|hyperliquid|dydx|gmx|crypto\.com|gemini exchange|okx|bitget|gate\.io|mexc|bitfinex|cash app|firstrade|trade ?zero|lightspeed trad(?:er|ing)|ig (?:trading|markets|group)|bitmart|usaa|navy federal|"
    r"revolut|chase (?:online|bank|mobile)|wells fargo|citibank|capital one|american express|predictit|draftkings|fanduel|bet365|"
    r"(?:review|confirm|preview|submit|complete)(?: your)?(?: (?:buy|sell|market|limit|trade))? orders?|"
    r"order (?:ticket|entry|preview|review|confirmation|summary)|open orders|buying power|open positions|"
    r"confirm (?:your )?(?:purchase|payment|transfer|trade|swap)|(?:stock|share|options?) (?:price|chain|quote)s?)(?![a-z])", re.I)
_TICKER = re.compile(r"\b(?:[Bb]uy|[Ss]ell|BUY|SELL|[Ss]hort|[Tt]rade)\s+(?:\d[\d.,]*\s+)?(?:shares? of\s+)?\$?[A-Z]{1,5}\b(?!\s+[A-Z]{2})|"
                     r"\b(?:Inc|Corp|Corporation|Company|Co|Ltd|PLC|ETF|Trust|Holdings|Group|N\.?V|S\.?A)\.?,? ?\((?!USA?\)|UK\)|EU\)|PDF\)|[A-E]\))[A-Z.:]{1,12}\)|"
                     r"(?:NYSE|NASDAQ|NasdaqGS|AMEX|CRYPTO|BINANCE|COINBASE)\s*:\s*[A-Z]|\b[A-Z]{2,5}[-/](?:USDT?|EUR|BTC)\b")
def _money_seen(text: str) -> bool:
    return is_money(text) or bool(_MONEY_WINDOW.search(text) or _MONEY_SEEN.search(text) or _TICKER.search(text))


# Programs that show the window of a script: which one it is, nobody can see from outside.
RUNTIMES = frozenset({"python", "pythonw", "python3", "py", "pyw", "java", "javaw", "node", "electron", "dotnet",
                      "autohotkey", "autohotkey64", "ruby", "deno", "bun", "nw", "tclsh", "wish", "msedgewebview2"})

_ADDRESS = re.compile(r"(?:([a-z][a-z0-9+.-]*):(?://)?)?(?:[^\s/@]*@)?(\[[0-9a-f:.]+\]|[^\s/?#:\[\]]+)?(?::\d+)?([/?#]\S*)?", re.I)
_MONEY_HOST = re.compile(
    r"(?:^|\.)(?:tradingview|fidelity|vanguard|schwab|tdameritrade|etrade|interactivebrokers|ibkr|webull|moomoo|futunn|merrilledge|"
    r"ml|etoro|plus500|trading212|home\.saxo|tastytrade|tradier|questrade|wealthsimple|public|m1|acorns|sofi|stash|"
    r"betterment|wealthfront|ninjatrader|tradovate|topstepx?|tradestation|thinkorswim|alpaca|metamask|phantom|uniswap|"
    r"pancakeswap|raydium|jup|hyperliquid|dydx|gmx|aave|opensea|crypto|gemini|okx|bitget|gate|mexc|bitfinex|kraken|cash|"
    r"wise|revolut|chase|wellsfargo|bankofamerica|citi|citibank|capitalone|americanexpress|usbank|pnc|ally|discover|"
    r"dexscreener|birdeye|pump|stocktwits|predictit|polymarket|kalshi|draftkings|fanduel|bet365|"
    r"firstrade|tradezero|lightspeed|ig|bitmart|ledger|usaa|navyfederal)"
    r"\.(?:com|org|net|io|app|exchange|fun|ag|finance|xyz|trade|fi|us|eu|ca|markets|co|uk|co\.uk|bank)$", re.I)
_NOT_TRADING = re.compile(r"(?:^|\.)gemini\.google\.com$", re.I)
_MONEY_PATH = re.compile(r"(?<!/wiki)/(?:checkouts?|cart|basket|orders?|order-?(?:ticket|entry|review)|place-?order|trad(?:e|es|ing)|buy|sell|swap|billing|"
                         r"payments?|pay|withdraw(?:als?)?|deposits?|transfers?|portfolio|positions|brokerage|wallet)(?=[/?#]|$)|[?&](?:view|page|tab|action|mode|screen|step|route|section)="
                         r"(?:checkout|cart|orders?|trad(?:e|es|ing)|buy|sell|swap|billing|payments?|pay|withdraw|transfer|portfolio)(?=[&#]|$)", re.I)
_INSIDE = re.compile(r"https?://([^/\s?#&:]+)", re.I)  # another site's address in an address: a copy or a translation of it
_BROWSERS_OWN = re.compile(r"(?:about:(?:newtab|home|privatebrowsing|preferences|settings)|(?:chrome|edge|brave|vivaldi|opera|arc|favorites)://(?:newtab|new-tab-page|new-tab-page-third-party|"
                           r"settings|history|bookmarks|favorites|home|startpage|version|whats-new)(?=[/?#]|$))\S*", re.I)
_NEAR_HOST = re.compile(r"^(?:localhost|\[.*\]|[\d.]+|0x[0-9a-f]+|[^.]+|.*\.(?:local|lan|home|internal|ts\.net|arpa|localhost))$", re.I)


def address(text: str | None, listed: Sequence[str] = ()) -> str:
    """What a browser shows (None: it can't be read): a line for the address bar and for every page in the
    window; the strictest counts. A site for money or trading is "money" whatever its title says; what can't
    be told, a file or a page on somebody's own computer, which may be a trading program's, is "hidden"."""
    if text is None:
        return "hidden"
    if is_listed([text, unquote(text)], listed):
        return "listed"
    found_all = {_one_address(line) for line in text.split("\n")}
    return "money" if "money" in found_all else "hidden" if "hidden" in found_all else ""


def _one_address(text: str) -> str:
    text = text.strip()
    if not re.search(r"\s", text):  # (else words to search for)
        text = re.sub(r"\s", "_", unquote(text))
    found = _ADDRESS.fullmatch(text)
    scheme, host, path = (found.group(1) or "", found.group(2) or "", found.group(3) or "") if found else ("", "", "")
    if scheme and text[len(scheme):].startswith(":") and not text[len(scheme):].startswith("://") and scheme.lower() != "about" and "." in scheme:
        scheme, host = "", scheme  # (example.com:8080)
    if not text or _BROWSERS_OWN.fullmatch(text):
        return ""
    if not found or not host or not (scheme or path or "." in host or host[0] == "[" or host.lower() == "localhost"):
        return "money" if _money_seen(text) else "hidden" if re.match(r"[a-z][a-z0-9+.-]*:\S", text, re.I) else ""  # (words to search for)
    if scheme and scheme.lower() not in ("http", "https"):  # (a file, an extension's own page such as a wallet's, the
        return "hidden"  # list of downloads, an empty page that another one fills)
    host = host.rstrip(".")
    if host.lower().endswith(".translate.goog"):
        return _one_address(host[:-len(".translate.goog")].replace("--", "\0").replace("-", ".").replace("\0", "-") + path) or ""
    if any(_MONEY_HOST.search(other) or is_money(other) for other in _INSIDE.findall(path)):
        return "money"
    if _NOT_TRADING.search(host):
        return ""
    if _MONEY_HOST.search(host) or _MONEY_PATH.search(path) or is_money(host) or _MONEY_WINDOW.search(host.replace(".", " ")):
        return "money"
    return "hidden" if _NEAR_HOST.match(host) else ""


def screen(*, program_: str, title: str, typed: str = "", sensitive: bool = False, command_like: bool = False,
           deletes: bool = False, submits: bool = False, listed: Sequence[str] = ()) -> str:
    """One action with the mouse or the keyboard, in the window ``title`` of ``program_``.
    ``deletes``: Shift+Delete. ``submits``: Ctrl+Enter, which sends in most mail and chat programs."""
    where = f"{program_} {title}"
    if is_listed([where, typed], listed):
        return "listed"
    if _money_seen(where) or (typed and is_money(typed)):
        return "money"
    if RUNTIMES.intersection(program_.lower().split()[:1]):
        return "hidden"
    if sensitive:
        return "sensitive"
    if command_like:
        return "types"
    return "delete" if deletes else "sends" if submits else ""
