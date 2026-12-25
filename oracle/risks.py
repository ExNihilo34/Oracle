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

``command`` also reads the scripts a command starts (``python bot.py``): what ``bot.py`` does counts
as much as the line that starts it. Nothing here logs a command, a path or a file's text.
"""

from __future__ import annotations

import ast
import builtins
import os
import re
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

# The risk -> how the question explains itself ("Oracle is asking because ..."). The word travels
# between two machines (``oracle.reach``); a machine that doesn't know a word asks.
WHY = {
    "money": "it may affect trading, real money or live mode",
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
ALWAYS = frozenset({"money", "listed"})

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
    r"(?<![a-z])(?:bank(?:ing)?|pay(?:ment|ments|ing)?|checkout|check out|brokers?|invest(?:ing|ments?)?|wallet|portfolio|"
    r"place (?:your )?order|buy now|cart|billing)(?![a-z])", re.I)


def is_money(text: str) -> bool:
    return bool(_MONEY.search(text))


# ---------------------------------------------------------------------------
# Folder changes
# ---------------------------------------------------------------------------

# Text for people: what it says about trading changes nothing. In any other file it may be a setting.
_PROSE = frozenset({".md", ".txt", ".rst", ".csv", ".tsv", ".html", ".htm", ".rtf", ".tex", ".srt", ".vtt", ".log"})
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
    if any(is_money(str(path).replace("_", " ")) or is_money(str(path)) for path in paths):
        return "money"
    if tool in ("write_file", "edit_file") and os.path.splitext(split[-1][-1])[1].lower() not in _PROSE:
        if is_money(changed):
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
                   r"powershell|cmd)\b", re.I),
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
                   r"\bsc(?:\.exe)?\s+(?:create|delete|config|stop|start)\b|\bnet(?:\.exe)?\s+(?:user|localgroup|share|stop|start|accounts)\b|"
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
        re.compile(r"\bdiscord(?:app)?\.com/api/webhooks|\bhooks\.slack\.com|\bapi\.telegram\.org", re.I))),
    ("remote", (
        re.compile(_AT + r"(?:ssh|psexec(?:64)?|winrs|mosh|enter-pssession|new-pssession)" + _END, re.I),
        re.compile(r"\binvoke-command\b[^\n]*-computername", re.I))),
    ("oracle", (
        re.compile(r"/api/(?:approvals|settings)\b|\bapprovalmode\b|\balwaysask\b|\boracle[/\\][^\n\"']*config\.json|:8484\b|"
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
_SAVED = re.compile(r"\s(?:-o|--output|-outfile|-O)[ =]+[\"']?([^\s\"';&|]+)", re.I)

_MESSAGE = re.compile(r"(\bgit\b[^\n;&|]*?\s(?:-\w*m|--message)[ =])(?:\"[^\"$`]*\"|'[^']*')", re.I)
_REBUILT = re.compile(r"\b(?:rm|rimraf)\s+(?:-\w+\s+)*(?:[\"']?(?:\./)?(?:node_modules|__pycache__|\.pytest_cache|\.mypy_cache|"
                      r"\.ruff_cache|\.next)/?[\"']?(?:\s+|(?=[;&|\n]|$)))+(?=[;&|\n]|$)", re.I)

# Commands that only show something. A line of nothing but these is ordinary wherever it runs.
_LOOKS = frozenset({
    "ls", "dir", "cat", "type", "head", "tail", "more", "less", "grep", "egrep", "rg", "findstr", "pwd", "cd", "echo", "where",
    "which", "tree", "stat", "file", "wc", "sort", "uniq", "cut", "du", "df", "ps", "tasklist", "hostname", "whoami", "date",
    "uname", "sw_vers", "ver", "systeminfo", "uptime", "get-content", "gc", "get-childitem", "gci", "select-string", "sls",
    "select-object", "select", "sort-object", "measure-object", "format-table", "ft", "format-list", "fl", "out-string", "get-item",
    "get-process", "get-date", "get-location", "test-path", "get-service", "get-computerinfo", "get-filehash", "certutil",
    "shasum", "sha256sum", "md5sum", "nvidia-smi", "ipconfig", "ifconfig", "ping", "netstat", "write-host", "write-output", "printf"})
_GIT_LOOKS = frozenset({"status", "log", "diff", "show", "rev-parse", "ls-files", "blame", "describe", "shortlog"})


def _only_looks(command: str) -> bool:
    if re.search(r"[>`{(]|\$\(|-urlcache|-decode|-encode", command):
        return False
    for part in re.split(r"[\n;|&]+", command):
        words = part.split()
        if not words:
            continue
        name = re.sub(r"\.exe$", "", words[0].strip("\"'").lower())
        if name == "git" and len(words) > 1 and words[1].lower() in _GIT_LOOKS and "--output" not in part:
            continue
        if name not in _LOOKS or (name == "sort" and re.search(r"\s-\w*o", part)):
            return False
    return True


def _sends_with_curl(command: str) -> bool:
    for pattern, sends in ((_CURL, _CURL_SENDS), (_IWR, _IWR_SENDS)):
        for found in pattern.finditer(command):
            if sends.search(found.group(1)):
                hosts = _URL.findall(found.group(1))
                # (A request to a server on this computer goes nowhere; Oracle's own is another rule.)
                if not (_LOCAL.search(found.group(1)) and all(_LOCAL.match(host) for host in hosts)):
                    return True
    return False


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
    text = _REBUILT.sub("true", _MESSAGE.sub(r"\1''", text))
    # A caret, a backtick or quotes in the middle of a word are ways to write the same command.
    plain = re.sub(r"(?<=\w)(?:[\^`]|\"\"|'')(?=\w)", "", text)
    for risk, patterns in _RULES:
        if any(p.search(text) or p.search(plain) for p in patterns):
            return risk
        if risk == "fetched" and _runs_a_download(text):
            return risk
        if risk == "unreadable" and _COMPUTED.search(text) and _PIECES.search(text):
            return risk
        if risk == "stops" and _sends_with_curl(text):
            return "sends"
    if _INLINE_PYTHON.search(text):
        return next((risk for risk, pattern in _PYTHON_RULES if pattern.search(text)), "")
    return ""


# -- the scripts a command starts -------------------------------------------------------------

_SHELL_SCRIPTS = frozenset({".bat", ".cmd", ".ps1", ".psm1", ".sh", ".bash", ".zsh", ".command"})
_PYTHON = frozenset({".py", ".pyw"})
_OTHER_SCRIPTS = frozenset({".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php", ".lua", ".vbs"})
_SETTINGS = frozenset({".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".conf"})
MAX_FILES = 24
MAX_FILE_BYTES = 256 * 1024
_NAMED = re.compile(r"\"([^\"\n]{1,300})\"|'([^'\n]{1,300})'|([^\s\"'|;&<>()]{1,300})")
_CD = re.compile(r"\b(?:cd|chdir|pushd|set-location|sl)\s+(?:/d\s+)?(?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s\"'|;&<>()]+))", re.I)
_IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import|import[ \t]+([\w., \t]+))", re.M)


def _read(path: Path) -> str:
    try:
        with path.open("rb") as f:
            data = f.read(MAX_FILE_BYTES)
    except OSError:
        return ""
    text = data.decode("utf-16", "replace") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else data.decode("utf-8", "replace")
    return "\n".join(line[:2_000] for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"))


def _place(base: Path, name: str) -> Path | None:
    """The path a command line means. (Never one on the network: looking there tells that machine
    who is looking, before the person was asked.)"""
    name = os.path.expandvars(os.path.expanduser(name)).replace("\\", "/")
    return None if name.startswith("//") else base / name


def _file(base: Path, name: str) -> Path | None:
    try:
        path = _place(base, name)
        return path if path is not None and path.is_file() else None
    except (OSError, ValueError, RuntimeError):
        return None


def _named_files(text: str, bases: Sequence[Path]) -> list[Path]:
    """The scripts and settings files that a command line names and that are there."""
    names = [a or b or c for a, b, c in _NAMED.findall(text)]
    names += [f"{m.replace('.', '/')}{end}" for m in re.findall(r"\s-m\s+([\w.]+)", text) for end in (".py", "/__main__.py")]
    if re.search(r"\b(?:npm|yarn|pnpm|bun)\b", text):
        names.append("package.json")
    if re.search(r"\bmake\b", text):
        names.append("Makefile")
    found = []
    for name in names:
        ending = os.path.splitext(name)[1].lower()
        if ending in _SHELL_SCRIPTS | _PYTHON | _OTHER_SCRIPTS | _SETTINGS or name == "Makefile":
            found += [path for base in bases if (path := _file(base, name.lstrip("&@"))) is not None]
    return found


def _imports(text: str, folder_: Path) -> list[Path]:
    found = []
    for source, plain in _IMPORT.findall(text):
        for name in [source] if source else [part.split()[0] for part in plain.split(",") if part.split()]:
            stem = name.lstrip(".").replace(".", "/")
            if stem:
                found += [path for end in (".py", "/__init__.py") if (path := _file(folder_, stem + end)) is not None]
    return found


def _scripts(text: str, folder_: str, listed: Sequence[str]) -> str:
    """The risk of what the scripts do that ``text`` starts. A script it names counts in full; what
    that one imports, and settings files, only for money (nearly every program deletes a file)."""
    if folder_.replace("\\", "/").startswith("//"):
        return ""
    bases = [Path(folder_ or ".")]
    for a, b, c in _CD.findall(text):
        target = _place(bases[-1], a or b or c)
        if target is not None:
            bases.append(target)
    todo = [(path, True) for path in _named_files(text, bases)]
    seen: set[str] = set()
    risk = ""
    while todo and len(seen) < MAX_FILES:
        path, full = todo.pop(0)
        if str(path) in seen:
            continue
        seen.add(str(path))
        body, ending = _read(path), path.suffix.lower()
        if is_listed([path.name], listed):
            return "listed"
        if is_money(body) or is_money(path.name):
            return "money"
        if ending in _PYTHON:
            risk = risk or (_python(body) if full else "")
            todo += [(p, False) for p in _imports(body, path.parent)]
        elif ending in _SHELL_SCRIPTS:
            risk = risk or (_shell(body) if full else "")
            todo += [(p, full) for p in _named_files(body, [path.parent, bases[0]])]
        elif ending in _OTHER_SCRIPTS and full and _NODE_RISK.search(body):
            risk = risk or "delete"
    return risk


def command(text: str, folder_: str = "", *, listed: Sequence[str] = (), read: bool = True) -> str:
    """A command in the terminal. ``folder_``: where it runs. ``read``: look into the scripts it
    starts (only on the machine that runs it)."""
    if _only_looks(text):
        return "secret" if any(p.search(text) for p in _RULES[0][1]) else ""
    if is_listed([text, folder_], listed):
        return "listed"
    if is_money(text) or is_money(folder_):
        return "money"
    inside = _scripts(text, folder_, listed) if read else ""
    return inside if inside in ALWAYS else _shell(text) or inside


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
_STARTS_PROGRAMS = re.compile(r"\bsubprocess\b|\bos\.(?:system|popen|exec\w*|spawn\w*|startfile)\b|\bpty\.spawn\b|\bcreate_subprocess")


def _python(code: str) -> str:
    """The risk of a Python program, money aside."""
    for risk, pattern in _PYTHON_RULES:
        if pattern.search(code):
            return risk
    for found in _POSTS.finditer(code):
        if not _LOCAL.search(found.group(1) or ""):
            return "sends"
    if _STARTS_PROGRAMS.search(code):
        return _shell("\n".join(_strings(code)))
    return ""


def _strings(code: str) -> list[str]:
    """The texts in a program, and its lists of texts as one line each (``["rm", "-rf", "x"]``)."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return [code]
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
        elif isinstance(node, (ast.List, ast.Tuple)):
            out.append(" ".join(e.value if isinstance(e, ast.Constant) and isinstance(e.value, str) else "_" for e in node.elts))
    return out


def program(code: str, folder_: str = "", *, listed: Sequence[str] = ()) -> str:
    """A program for ``run_python``. A plain calculation is ordinary whatever it is about: it
    touches nothing."""
    if is_calculation(code):
        return ""
    if is_listed([code], listed):
        return "listed"
    if is_money(code):
        return "money"
    inside = _scripts("\n".join(_strings(code)), folder_, listed) if _STARTS_PROGRAMS.search(code) else ""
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


def screen(*, program_: str, title: str, typed: str = "", sensitive: bool = False, command_like: bool = False,
           deletes: bool = False, submits: bool = False, listed: Sequence[str] = ()) -> str:
    """One action with the mouse or the keyboard, in the window ``title`` of ``program_``.
    ``deletes``: Shift+Delete. ``submits``: Ctrl+Enter, which sends in most mail and chat programs."""
    where = f"{program_} {title}"
    if is_listed([where, typed], listed):
        return "listed"
    if is_money(where) or _MONEY_WINDOW.search(where) or (typed and is_money(typed)):
        return "money"
    if sensitive:
        return "sensitive"
    if command_like:
        return "types"
    return "delete" if deletes else "sends" if submits else ""
