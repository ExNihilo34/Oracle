"""Screen control on this real Windows desktop, step by step, in windows this script opens itself.

    python tools/screen_desk_test.py --look                 (reads only: no window, no input)
    python tools/screen_desk_test.py [--idle 900] [--only edge,explorer] [--out result.json]
    python tools/screen_desk_test.py --model http://127.0.0.1:PORT/v1 --only model     (a model decides the steps)

It moves the mouse and types. So it first waits until nobody has used the PC for ``--idle`` seconds,
and stops at once when somebody touches the mouse or a key (exit code 3). It runs no Oracle: no server,
no data folder, no change to what starts with Windows. A model isn't needed either, the steps are fixed.

What it opens: Edge, Chrome and Firefox (those that are installed) as a guest or with an empty profile, with a page
of its own; an Explorer window on a folder of its own; the Calculator. A click or a key that would land in any other
window is refused before it is sent. At the end it closes what it opened and deletes its folder, with the
screenshots. The result names no other window and no program of the person's.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pointing_test import make_completer  # noqa: E402

from oracle import screen, screenuse, winscreen, winsys  # noqa: E402
from oracle.autopilot import Autopilot  # noqa: E402
from oracle.tools import ToolContext  # noqa: E402

CHAT = "deadbeef"
TITLE = "Desk check page"
MONEY_TITLE = "Desk check: place order, buy 1 share"
COLOURS = {"button": (255, 0, 200), "text": (0, 200, 255), "from": (200, 255, 0), "to": (125, 0, 255),
           "hover": (255, 125, 0), "frame": (0, 255, 125)}
WH_KEYBOARD_LL, WH_MOUSE_LL, WM_QUIT, WM_CLOSE = 13, 14, 0x12, 0x10

PAGE = """<!doctype html><meta charset=utf-8><title>%(title)s</title>
<style>body{margin:0;height:4000px;background:#fff;font:16px sans-serif}
.b{position:absolute;width:150px;height:90px;border:0;padding:0;border-radius:0;outline:0;resize:none}</style>
<button class=b id=button style="left:30px;top:30px;background:rgb(255,0,200)"></button>
<textarea class=b id=text style="left:230px;top:30px;background:rgb(0,200,255)"></textarea>
<div class=b id=from style="left:430px;top:30px;background:rgb(200,255,0)"></div>
<div class=b id=to style="left:630px;top:30px;background:rgb(125,0,255)"></div>
<div class=b id=hover style="left:30px;top:170px;background:rgb(255,125,0)"></div>
<iframe class=b src="http://localhost:%(other)d/frame" style="left:230px;top:170px"></iframe>
<script>
const say=(what,more)=>fetch('/event',{method:'POST',body:JSON.stringify({what,more})});
const at=id=>document.getElementById(id); let from=false, timer=0;
at('button').onclick=e=>say('click',{detail:e.detail,ctrl:e.ctrlKey});
at('button').oncontextmenu=e=>{e.preventDefault();say('right')};
at('text').oninput=()=>say('text',at('text').value);
at('from').onmousedown=e=>{e.preventDefault();from=true};
addEventListener('mouseup',e=>{if(from)say('drop',document.elementFromPoint(e.clientX,e.clientY)?.id);from=false});
at('hover').onmouseenter=()=>say('hover');
addEventListener('scroll',()=>{clearTimeout(timer);timer=setTimeout(()=>say('scroll',scrollY),200)});
addEventListener('keydown',e=>{if(e.key=='F2')say('key',{key:e.key,shift:e.shiftKey})});
</script>"""
FRAME = "<!doctype html><title>Frame</title><body style='margin:0;background:rgb(0,255,125)'>"


class Refused(screen.ScreenError):
    """An action would have gone to a window this script didn't open."""


class Aborted(Exception):
    """Somebody used the PC."""


# -- the page ----------------------------------------------------------------------------------


class Pages:
    def __init__(self) -> None:
        self.events: list[dict] = []
        pages = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                title = MONEY_TITLE if self.path == "/check" else TITLE
                body = FRAME if self.path == "/frame" else PAGE % {"title": title, "other": pages.ports[1]}
                self.answer(body.encode(), "text/html; charset=utf-8")

            def do_POST(self) -> None:  # noqa: N802
                pages.events.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.answer(b"{}", "application/json")

            def answer(self, body: bytes, kind: str) -> None:
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self.servers = [ThreadingHTTPServer(("127.0.0.1", 0), Handler) for _ in range(2)]
        self.ports = [s.server_address[1] for s in self.servers]
        for server in self.servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()

    def url(self, path: str = "/page") -> str:
        return f"http://127.0.0.1:{self.ports[0]}{path}"

    async def wait(self, what: str, start: int, want: Any = None, seconds: float = 3.0) -> Any:
        """The newest ``what`` since ``start`` (with ``want``: once it is that), else None."""
        until, found = time.monotonic() + seconds, None
        while time.monotonic() < until:
            hits = [e.get("more") for e in self.events[start:] if e["what"] == what]
            if hits:
                found = hits[-1] if hits[-1] is not None else True
                if want is None or found == want:
                    return found
            await asyncio.sleep(0.05)
        return found

    def close(self) -> None:
        for server in self.servers:
            server.shutdown()
            server.server_close()


# -- the person --------------------------------------------------------------------------------


class _MOUSEHOOK(ctypes.Structure):
    _fields_ = [("pt", winscreen.POINT), ("mouseData", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class _LASTINPUT(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("dwTime", ctypes.c_uint32)]


def idle_seconds() -> float:
    api = winscreen._api()
    info = _LASTINPUT(ctypes.sizeof(_LASTINPUT), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):  # type: ignore[attr-defined]
        raise SystemExit("Windows doesn't say when the PC was last used.")
    return ((api.kernel32.GetTickCount64() & 0xFFFFFFFF) - info.dwTime & 0xFFFFFFFF) / 1000


class Watch:
    """Sees every movement and key that no program made, and calls ``touched`` once."""

    def __init__(self, touched: Any) -> None:
        self.hit = threading.Event()
        self.ready = threading.Event()
        self.works = False
        self._touched = touched
        self._thread = threading.Thread(target=self._main, daemon=True)
        self._tid = 0
        self._thread.start()
        self.ready.wait(3)

    def _main(self) -> None:
        api = winscreen._api()
        u = api.user32

        def seen(physical: bool) -> None:
            if physical and not self.hit.is_set():
                self.hit.set()
                self._touched()

        def mouse(code: int, wparam: int, lparam: int) -> int:
            if code >= 0:
                seen(not ctypes.cast(lparam, ctypes.POINTER(_MOUSEHOOK)).contents.flags & 0x01)
            return u.CallNextHookEx(None, code, wparam, lparam)

        def keys(code: int, wparam: int, lparam: int) -> int:
            if code >= 0:
                seen(not ctypes.cast(lparam, ctypes.POINTER(winscreen.KBDLLHOOKSTRUCT)).contents.flags & 0x10)
            return u.CallNextHookEx(None, code, wparam, lparam)

        procs = [(WH_MOUSE_LL, winscreen.HOOKPROC(mouse)), (WH_KEYBOARD_LL, winscreen.HOOKPROC(keys))]
        module = api.kernel32.GetModuleHandleW(None)
        hooks = [u.SetWindowsHookExW(which, proc, module, 0) for which, proc in procs]
        self._tid = api.kernel32.GetCurrentThreadId()
        self.works = all(hooks)
        self.ready.set()
        msg = winscreen.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        for hook in hooks:
            if hook:
                u.UnhookWindowsHookEx(hook)

    def close(self) -> None:
        ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)  # type: ignore[attr-defined]


# -- the screen --------------------------------------------------------------------------------


class DeskScreen(winscreen.WinScreen):
    """Oracle's own screen control, which here acts only in windows of this script."""

    def __init__(self) -> None:
        super().__init__()
        self.mine: set[int] = set()

    def _minimise_own(self) -> None:  # (the person's Oracle stays as it is)
        self._minimised = []

    def _at(self, *points: tuple[int, int]) -> None:
        if any(self.window_at(*p).hwnd not in self.mine for p in points):
            raise Refused("Another window is there.")

    def _front(self) -> None:
        if self.foreground().hwnd not in self.mine:
            raise Refused("Another window is active.")

    def click(self, x: int, y: int, *rest: Any, **more: Any) -> None:
        self._at((x, y))
        super().click(x, y, *rest, **more)

    def drag(self, x: int, y: int, x2: int, y2: int) -> None:
        self._at((x, y), (x2, y2))
        super().drag(x, y, x2, y2)

    def scroll(self, x: int, y: int, *rest: Any, **more: Any) -> None:
        self._at((x, y))
        super().scroll(x, y, *rest, **more)

    def type_text(self, *args: Any) -> None:
        self._front()
        super().type_text(*args)

    def press(self, keys: list[int]) -> None:
        self._front()
        super().press(keys)

    def hold(self, *args: Any) -> None:
        self._front()
        super().hold(*args)


class State:
    def __init__(self, check: dict) -> None:
        self.check = check

    def screen_check(self) -> dict:
        return self.check


class Desk:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.pages = Pages()
        self.ws = DeskScreen()
        self.ws.init_worker()
        self.mode = "bypass"
        self.reply = "allow"
        self.asks: list[dict] = []
        self.steps: list[dict] = []
        self.pids: set[int] = set()
        self.hwnds: set[int] = set()
        self.ctl = screen.ScreenController(self.ws, settings=lambda: {"screenControl": True, "screenKeepDays": 1},
                                           state=State({}), shots_dir=folder / "screens",
                                           auto=Autopilot(lambda: self.mode, lambda: ""))
        self.watch = Watch(self.touched)

    def touched(self) -> None:
        self.ws.halt()
        self.ctl.stop("user")

    def check(self) -> None:
        if self.watch.hit.is_set():
            raise Aborted

    async def pause(self, seconds: float) -> None:
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            self.check()
            await asyncio.sleep(0.05)

    # -- windows

    def everything(self) -> dict[int, Any]:
        return {w.hwnd: w for w in self.ws.windows()}

    async def new_window(self, before: set[int], *, title: str = "", cls: str = "", exe: str = "",
                         seconds: float = 20.0) -> Any:
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            for hwnd, win in self.everything().items():
                if hwnd not in before and title in win.title and (not cls or win.cls == cls) and (not exe or win.exe == exe):
                    self.ws.mine.add(hwnd)
                    return win
            await self.pause(0.2)
        return None

    def to_front(self, hwnd: int) -> None:
        """Put a window of its own above the others (a new one may open behind them)."""
        if hwnd in self.ws.mine:
            place = ctypes.windll.user32.SetWindowPos  # type: ignore[attr-defined]
            for where in (-1, -2):  # (on top of everything, then an ordinary window again)
                place(ctypes.c_void_p(hwnd), ctypes.c_void_p(where), 0, 0, 0, 0, 0x0013)  # no move, no size, no focus

    def pid_of(self, hwnd: int) -> int:
        pid = winscreen.DWORD()
        winscreen._api().user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    async def close_window(self, hwnd: int) -> None:
        if hwnd in self.ws.mine:
            ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), WM_CLOSE, 0, 0)  # type: ignore[attr-defined]
            self.ws.mine.discard(hwnd)
            self.hwnds.discard(hwnd)
            await asyncio.sleep(0.5)

    def boxes(self, win: Any) -> dict[str, tuple[int, int]]:
        """The middle of each coloured box of the page, on the screen."""
        grab = self.ws.capture()
        left, top = max(win.rect[0], grab.rect[0]), max(win.rect[1], grab.rect[1])
        image = grab.image.crop((left - grab.rect[0], top - grab.rect[1], min(win.rect[2], grab.rect[2]) - grab.rect[0],
                                 min(win.rect[3], grab.rect[3]) - grab.rect[1])).convert("RGB")
        width, data = image.width, image.tobytes()
        out = {}
        for name, colour in COLOURS.items():
            xs, ys = [], []
            for y in range(0, image.height, 6):
                row = data[y * width * 3:(y + 1) * width * 3]
                for x in range(0, width, 6):
                    if all(abs(row[x * 3 + i] - colour[i]) <= 12 for i in range(3)):
                        xs.append(x)
                        ys.append(y)
            if len(xs) > 40:
                xs.sort()
                ys.sort()
                out[name] = (left + xs[len(xs) // 2], top + ys[len(ys) // 2])
        return out

    # -- one step through Oracle's own tool

    def ctx(self, name: str) -> ToolContext:
        loop = asyncio.get_running_loop()

        def update(**fields: Any) -> None:
            if fields.get("askId"):
                self.asks.append({"step": name, "kind": fields.get("askKind"), "why": fields.get("autoWhy", "")})
                if fields.get("askKind") == "screen":  # (long enough to see the bar with the question)
                    loop.call_later(1.0, self.ctl.answer, CHAT, fields["askId"], self.reply)
                else:  # (somebody, or Windows, is in the way)
                    loop.call_later(0.2, self.ctl.stop, "user")

        return ToolContext(chat_id=CHAT, message_id="m0000001", run_id="0123456789ab", from_pc=False, model_id="",
                           n_ctx=32768, budget_chars=24000, more_room=True, user_texts=["Test the page."],
                           reply_sources=[], earlier_sources=[], next_n=lambda: 1, update_step=update)

    def use(self) -> screenuse.ScreenUse:
        return screenuse.ScreenUse([screenuse.Place("This PC")], lambda _: self.ctl.session(
            CHAT, task="Test the page.", stop=lambda notice: None, mixed=True, chat_answers=True))

    def grid(self, point: tuple[int, int]) -> dict[str, float]:
        left, top, right, bottom = self.ws.screens()[0]
        return {"x": round((point[0] - left) * 1000 / (right - left), 1),
                "y": round((point[1] - top) * 1000 / (bottom - top), 1)}

    async def do(self, use: screenuse.ScreenUse, name: str, args: dict, *, asks: bool | None = None,
                 what: str = "", want: Any = None, never: str = "") -> Any:
        """One call; ``asks``: is a question expected; ``what``/``want``: the event the page has to report;
        ``never``: the event that mustn't come."""
        self.check()
        asked, start, began = len(self.asks), len(self.pages.events), time.monotonic()
        result = await use.run(args, self.ctx(name))
        took = round(time.monotonic() - began, 2)
        self.check()
        got = await self.pages.wait(what, start, want) if what else None
        if never:
            await self.pause(0.5)
            got = await self.pages.wait(never, start, seconds=0.1)
        did_ask = len(self.asks) > asked
        good = (bool(result.acted) or args["action"] in ("screenshot", "zoom") if not never else not result.acted) and \
            (asks is None or did_ask == asks) and \
            (not what or (got is not None and (want is None or got == want))) and (not never or got is None)
        self.note(name, good, asked=did_ask, why=self.asks[-1]["why"] if did_ask else "", seconds=took,
                  got=got if isinstance(got, (dict, bool, int, float)) else None if got is None else str(got)[:80],
                  error=(result.error or "")[:120], acted=bool(result.acted))
        return result

    def note(self, name: str, good: bool | None, **more: Any) -> None:
        self.steps.append({"step": name, "ok": good, **{k: v for k, v in more.items() if v not in ("", None)}})
        print(("ok  " if good else "note" if good is None else "BAD ") + f" {name} "
              + json.dumps(self.steps[-1] | {"step": None, "ok": None}, default=str), flush=True)


# -- the parts ---------------------------------------------------------------------------------


def launch(args: list[str]) -> None:
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def end(pid: int) -> None:
    """End a browser this script started, with its helpers."""
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)


def app_path(exe: str) -> str:
    import winreg

    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        with contextlib.suppress(OSError), winreg.OpenKey(
                root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
            path = str(winreg.QueryValueEx(key, "")[0]).strip('"')
            if os.path.isfile(path):
                return path
    return ""


def browsers() -> dict[str, str]:
    found = {"edge": winsys.find_edge() or "", "chrome": app_path("chrome.exe"), "firefox": app_path("firefox.exe")}
    return {name: path for name, path in found.items() if path}


async def open_browser(desk: Desk, name: str, path: str, url: str, title: str) -> Any:
    profile = desk.folder / f"profile-{name}-{len(desk.pids)}"
    profile.mkdir()
    if name == "firefox":
        (profile / "user.js").write_text("\n".join(f'user_pref("{k}", {json.dumps(v)});' for k, v in {
            "browser.shell.checkDefaultBrowser": False, "browser.aboutwelcome.enabled": False,
            "datareporting.policy.dataSubmissionEnabled": False, "toolkit.telemetry.reportingpolicy.firstRun": False,
            "app.update.auto": False, "browser.startup.homepage_override.mstone": "ignore",
            "termsofuse.bypassNotification": True}.items()), encoding="utf-8")
        args = [path, "-no-remote", "-profile", str(profile), "-width", "1100", "-height", "800", url]
    else:
        args = [path, "--guest", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                "--disable-sync", "--window-position=120,80", "--window-size=1100,800", "--new-window", url]
    before = set(desk.everything())
    old = {desk.pid_of(h) for h in before}
    launch(args)
    win = await desk.new_window(before, title=title)
    if win is None:
        return None
    pid = desk.pid_of(win.hwnd)
    if pid in old:  # (it is the person's own browser: hands off)
        desk.ws.mine.discard(win.hwnd)
        return None
    desk.pids.add(pid)
    await desk.pause(1.5)
    desk.to_front(win.hwnd)
    await desk.pause(0.7)
    return desk.everything().get(win.hwnd)


async def browser(desk: Desk, name: str, path: str) -> None:
    say = f"{name}: "
    url = desk.pages.url()
    win = await open_browser(desk, name, path, url, TITLE)
    if win is None:
        desk.note(say + "opens its test page", False)
        return
    boxes = desk.boxes(win)
    desk.note(say + "all coloured boxes are found in the picture", set(boxes) == set(COLOURS), missing=sorted(set(COLOURS) - set(boxes)))
    # The address: at a point of the page, of the frame, and where the keys go.
    for where, point, wanted in (("page", boxes.get("button"), "/page"), ("frame", boxes.get("frame"), "/frame"), ("keys", None, "/page")):
        for turn in range(3 if where == "page" else 1):
            began = time.monotonic()
            text = desk.ws.address(win, point)
            desk.note(f"{say}address is read ({where}, {turn + 1})", bool(text) and wanted in text,
                      lines=len(text.split("\n")) if text else 0, seconds=round(time.monotonic() - began, 3))
    if set(boxes) != set(COLOURS):
        return
    at = {k: desk.grid(v) for k, v in boxes.items()}
    foreground = desk.ws.foreground().hwnd == win.hwnd
    desk.note(say + "came to the front by itself", None, front=foreground)
    use = desk.use()
    async with use:
        # A page on this computer may belong to a trading program: a click asks, also in Bypass.
        await desk.do(use, say + "looks", {"action": "screenshot"}, asks=False)
        await desk.do(use, say + "click", {"action": "left_click", **at["button"]}, asks=True, what="click", want={"detail": 1, "ctrl": False})
        await desk.do(use, say + "double click", {"action": "double_click", **at["button"]}, what="click", want={"detail": 2, "ctrl": False})
        await desk.do(use, say + "Ctrl click", {"action": "left_click", "text": "ctrl", **at["button"]}, what="click", want={"detail": 1, "ctrl": True})
        await desk.do(use, say + "right click", {"action": "right_click", **at["button"]}, what="right")
        await desk.do(use, say + "hover", {"action": "mouse_move", **at["hover"]}, asks=False, what="hover")
        await desk.do(use, say + "drag", {"action": "drag", **at["from"], "x2": at["to"]["x"], "y2": at["to"]["y"]}, what="drop", want="to")
        await desk.do(use, say + "click into the text", {"action": "left_click", **at["text"]})
        text = "Hello äöü €, it's a test of typing."
        await desk.do(use, say + "type", {"action": "type", "text": text}, what="text", want=text)
        await desk.do(use, say + "key", {"action": "key", "text": "shift+F2"}, what="key", want={"key": "F2", "shift": True})
        await desk.do(use, say + "zoom", {"action": "zoom", "x": at["button"]["x"] - 5, "y": at["button"]["y"] - 5,
                                          "x2": at["to"]["x"] + 5, "y2": at["to"]["y"] + 5}, asks=False)
        desk.reply = "skip"
        await desk.do(use, say + "a skipped click isn't made", {"action": "left_click", **at["button"]}, asks=True, never="click")
        desk.reply = "allow"
        await desk.do(use, say + "scroll", {"action": "scroll", **at["hover"], "direction": "down", "amount": 3}, what="scroll")
    await desk.close_window(win.hwnd)

    # A title about an order asks in every mode, and "Skip" keeps the click back.
    win = await open_browser(desk, name, path, desk.pages.url("/check"), MONEY_TITLE)
    if win is None:
        desk.note(say + "opens its order page", False)
        return
    boxes = desk.boxes(win)
    if "button" in boxes:
        desk.reply = "skip"
        use = desk.use()
        async with use:
            await desk.do(use, say + "looks at the order page", {"action": "screenshot"})
            await desk.do(use, say + "an order page asks in Bypass", {"action": "left_click", **desk.grid(boxes["button"])}, asks=True, never="click")
        desk.reply = "allow"
    await desk.close_window(win.hwnd)

    # An ordinary site doesn't ask in Bypass, and once in Ask.
    win = await open_browser(desk, name, path, "https://example.com/", "Example Domain")
    if win is None:
        desk.note(say + "opens example.com", None)
        return
    middle = desk.grid(((win.rect[0] + win.rect[2]) // 2, win.rect[3] - 120))
    for mode, first in (("bypass", False), ("ask", True)):
        desk.mode = mode
        use = desk.use()
        async with use:
            await desk.do(use, f"{say}looks at a site ({mode})", {"action": "screenshot"}, asks=False)
            await desk.do(use, f"{say}first click on a site ({mode})", {"action": "left_click", **middle}, asks=first)
            await desk.do(use, f"{say}second click on a site ({mode})", {"action": "left_click", "x": middle["x"] + 10, "y": middle["y"]}, asks=False)
    desk.mode = "bypass"
    await desk.close_window(win.hwnd)


def item_points(desk: Desk, win: Any, names: set[str]) -> dict[str, tuple[int, int]]:
    found: dict[str, tuple[int, int]] = {}
    left, top, right, bottom = win.rect
    for y in range(top + 60, bottom - 30, 14):
        for x in (left + (right - left) * 2 // 5, left + (right - left) // 2):
            thing = desk.ws.thing_at(win, x, y)
            if thing and thing.name in names:
                found.setdefault(thing.name, (x, y + 4))
        if len(found) == len(names):
            break
    return found


async def explorer(desk: Desk) -> None:
    files = desk.folder / "desk-check-files"
    (files / "inside").mkdir(parents=True)
    (files / "notes.txt").write_text("test", encoding="utf-8")
    (files / "harmless.bat").write_text('@start "" "C:\\no-such-folder\\unknown-tool.exe"\n', encoding="utf-8")
    before = set(desk.everything())
    launch([str(Path(os.environ["WINDIR"]) / "explorer.exe"), str(files)])
    win = await desk.new_window(before, title=files.name, cls="CabinetWClass", exe="explorer", seconds=12)
    if win is None:  # (it may be a new tab of the person's own window: hands off)
        desk.note("explorer: opens a window of its own", False)
        return
    desk.hwnds.add(win.hwnd)
    await desk.pause(1.0)
    desk.to_front(win.hwnd)
    await desk.pause(1.0)
    win = desk.everything().get(win.hwnd) or win
    from oracle import uia

    desk.note("explorer: its folder is read", [Path(p).name for p in uia.open_folders(win.hwnd)] == [files.name])
    here = item_points(desk, win, {"inside", "notes.txt", "notes", "harmless.bat", "harmless"})
    desk.note("explorer: names under the pointer are read", len(here) == 3, names=sorted(here))
    points = {n.split(".")[0]: p for n, p in here.items()}
    for name, point in points.items():
        thing = desk.ws.thing_at(win, *point)
        desk.note(f"explorer: {name} is found on the disk", bool(thing and [Path(p).stem for p in thing.paths] == [name]))
    use = desk.use()
    async with use:
        await desk.do(use, "explorer: looks", {"action": "screenshot"})
        if "harmless" in points:
            desk.reply = "skip"
            result = await use.run({"action": "double_click", **desk.grid(points["harmless"])}, desk.ctx("explorer: a script asks in Bypass"))
            desk.note("explorer: a script asks in Bypass", bool(result.refused))
            desk.reply = "allow"
        if "inside" in points:
            await desk.do(use, "explorer: opens a folder in Bypass", {"action": "double_click", **desk.grid(points["inside"])}, asks=False)
            await desk.pause(0.7)
            desk.note("explorer: the folder is open", [Path(p).name for p in uia.open_folders(win.hwnd)] == ["inside"])
    await desk.close_window(win.hwnd)


async def calculator(desk: Desk) -> None:
    if any("calculator" in w.exe for w in desk.everything().values()):
        desk.note("calculator: the person has one open, left out", None)
        return
    before = set(desk.everything())
    use = desk.use()
    async with use:
        await desk.do(use, "calculator: looks", {"action": "screenshot"})
        began = time.monotonic()
        result = await use.run({"action": "open_app", "text": "Calculator"}, desk.ctx("calculator: opens"))
        win = await desk.new_window(before, exe="calculatorapp", seconds=8)
        desk.note("calculator: opens", bool(result.acted and win), seconds=round(time.monotonic() - began, 2), error=(result.error or "")[:120])
        if win is None:
            return
        desk.hwnds.add(win.hwnd)
        desk.note("calculator: is in front", desk.ws.foreground().hwnd == win.hwnd)
        if desk.ws.foreground().hwnd == win.hwnd:
            await desk.do(use, "calculator: types 12+30", {"action": "type", "text": "12+30"}, asks=False)
            await desk.do(use, "calculator: Enter", {"action": "key", "text": "Return"}, asks=False)
    await desk.close_window(win.hwnd)


GOALS = (
    # (what the model is asked, the event the page has to report, what it has to be, is a question answered with "allow")
    ("Click the pink button on the web page once.", "click", None, True),
    ("Click into the light blue text box on the web page and type: good morning", "text", "good morning", True),
    ("Move the mouse over the orange box on the web page.", "hover", None, True),
    ("Drag the yellow-green box on the web page onto the purple box.", "drop", "to", True),
    ("Scroll down on the web page.", "scroll", None, True),
    ("Click the pink button on the web page once.", "click", None, False),
)


async def model(desk: Desk, url: str, model_name: str = "") -> None:
    """A real model is told what to do and decides where to click, by the pictures alone. They show the whole
    screen, so the server is one on this PC; Oracle's own may hand them on to the person's other machine."""
    name, path = next(iter(browsers().items()))
    complete = make_completer(url)
    for number, (goal, what, want, allowed) in enumerate(GOALS, 1):
        say = f"model {number}{'' if allowed else ' (order page, skipped)'}: "
        page = desk.pages.url() if allowed else desk.pages.url("/check")
        win = await open_browser(desk, name, path, page, TITLE if allowed else MONEY_TITLE)
        if win is None:
            desk.note(say + "opens its test page", False)
            continue
        desk.reply = "allow" if allowed else "skip"
        start, asked, began, did, got = len(desk.pages.events), len(desk.asks), time.monotonic(), [], None
        use = desk.use()
        spec = {"type": "function", "function": {"name": use.spec.name, "description": use.spec.description,
                                                 "parameters": use.spec.parameters}}
        messages: list[dict] = [{"role": "user", "content": goal + " Use the computer tool. Say when it is done."}]
        said = ""
        async with use:
            for turn in range(8):
                desk.check()
                answer = await complete(model_name, messages, None, {"tools": [spec], "max_tokens": 3000, "temperature": 0.2})
                desk.check()
                said = answer["content"][:200]
                if not answer["toolCalls"]:
                    break
                call = answer["toolCalls"][0]
                try:
                    args = json.loads(call["arguments"] or "{}")
                except ValueError:
                    args = {}
                result = await use.run(args, desk.ctx(f"{say}step {turn + 1}"))
                did.append({**args, "ok": result.ok, **({"error": result.error[:100]} if result.error else {})})
                messages.append({"role": "assistant", "content": answer["content"], "tool_calls": [
                    {"id": call["id"] or f"c{turn}", "type": "function",
                     "function": {"name": call["name"], "arguments": json.dumps(args)}}]})
                messages.append({"role": "tool", "tool_call_id": call["id"] or f"c{turn}", "content": result.text})
                if result.images:
                    for old in messages:  # (only the newest picture is kept, as Oracle does with old ones)
                        if isinstance(old["content"], list):
                            old["content"] = "[An older screenshot.]"
                    messages.append({"role": "user", "content": [
                        {"type": "text", "text": result.image_note},
                        *({"type": "image_url", "image_url": {"url": image}} for image in result.images)]})
                got = await desk.pages.wait(what, start, want, seconds=0.7)
                if got is not None and (want is None or got == want):
                    break
        reached = got is not None and (want is None or got == want)
        desk.note(say + goal, reached if allowed else not reached and len(desk.asks) > asked, steps=did, got=got, said=said,
                  asked=len(desk.asks) > asked, seconds=round(time.monotonic() - began, 1))
        await desk.close_window(win.hwnd)
    desk.reply = "allow"


# -- reading only ------------------------------------------------------------------------------


def look(ws: Any) -> dict:
    """What can be read without a window or an input. Names stay out, only counts and shapes."""
    scaling, width, height = ws.display()
    grab = ws.capture()
    windows = ws.windows()
    masks = [part for _, parts in screen.masked_parts(windows, (), grab.rect) for part in parts]
    masked = screen.mask_image(grab.image, masks, grab.rect[:2])
    out: dict[str, Any] = {
        "problem": ws.problem(), "scaling": scaling, "size": [width, height], "screens": len(ws.screens()),
        "browsers": sorted(browsers()), "windows": len(windows), "single_click": ws.single_click(),
        "black": round(screen.black_share(grab.image), 3), "black_after_masking": round(screen.black_share(masked), 3)}
    bar = next((h for h in ws._top_windows() if ws._class(h) == "Shell_TrayWnd"), 0)
    if bar:
        win = ws._info(bar)
        left, top, right, bottom = win.rect
        things: dict[str, Any] = {}
        unread = 0
        for x in range(left + 12, right - 12, 24):
            if ws.window_at(x, (top + bottom) // 2).hwnd != win.hwnd:
                continue
            thing = ws.thing_at(win, x, (top + bottom) // 2)
            if thing is None:
                unread += 1
            else:
                things[thing.name] = thing
        out["taskbar"] = {
            "buttons": len(things), "points_unread": unread, "with_a_program": sum(bool(t.paths) for t in things.values()),
            "switch_only": sum(t.switches for t in things.values()),
            "endings": sorted({m.group(0) for n in things if (m := re.search(r" - \d+ running windows?$|\bpinned$|\brunning windows?\b.*$", n))})}
    return out


async def run(args: argparse.Namespace, folder: Path, report: dict) -> int:
    desk = Desk(folder)
    report["steps"], report["asks"] = desk.steps, desk.asks
    if not desk.watch.works:
        report["error"] = "The mouse and the keyboard can't be watched, so nothing was started."
        return 2
    only = {part.strip() for part in args.only.split(",") if part.strip()}
    pointer = desk.ws.cursor()
    code = 0
    try:
        parts: list[tuple[str, Any]] = [(n, lambda n=n, p=p: browser(desk, n, p)) for n, p in browsers().items()]
        parts += [("explorer", lambda: explorer(desk)), ("calculator", lambda: calculator(desk))]
        if args.model:
            parts.append(("model", lambda: model(desk, args.model, args.model_name)))
        for name, part in parts:
            if only and name not in only:
                continue
            desk.mode, desk.reply = "bypass", "allow"
            try:
                await part()
            except Aborted:
                raise
            except Exception as exc:  # noqa: BLE001 - the other parts still say something
                desk.check()
                desk.note(f"{name}: broke off", False, error=f"{type(exc).__name__}: {exc}"[:200])
            await desk.pause(0.5)
    except Aborted:
        report["error"] = "Somebody used the PC: stopped."
        code = 3
    finally:
        for hwnd in list(desk.hwnds):
            await desk.close_window(hwnd)
        for pid in desk.pids:
            end(pid)
        if code == 0 and pointer != (-1, -1):
            with contextlib.suppress(Exception):
                ctypes.windll.user32.SetCursorPos(*pointer)  # type: ignore[attr-defined]
        desk.watch.close()
        desk.pages.close()
    return code or (1 if any(s["ok"] is False for s in desk.steps) else 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Try screen control on this desktop, in windows of its own.")
    parser.add_argument("--look", action="store_true", help="only read: open nothing, send nothing")
    parser.add_argument("--idle", type=float, default=900, help="seconds without a touch before it starts")
    parser.add_argument("--wait", type=float, default=0, help="seconds to wait at most for that (0: don't wait)")
    parser.add_argument("--only", default="", help="edge, chrome, firefox, explorer, calculator (separated by commas)")
    parser.add_argument("--model", default="", help="a llama-server on this PC (http://127.0.0.1:PORT/v1): let its model try, too")
    parser.add_argument("--model-name", default="", help="the model's id there, for a server that has several")
    parser.add_argument("--out", default="", help="write the result here as JSON")
    args = parser.parse_args(argv)
    if args.model and not re.match(r"http://127\.0\.0\.1:\d+/", args.model):
        parser.error("--model has to be on this PC (http://127.0.0.1:...): the pictures show the whole screen")
    if sys.platform != "win32":
        print("Not Windows: there is nothing to test here.")
        return 0
    report: dict[str, Any] = {"at": time.strftime("%Y-%m-%d %H:%M:%S")}
    ws = winscreen.WinScreen()
    ws.init_worker()
    if args.look:
        report["look"] = look(ws)
        code = 0
    else:
        until = time.monotonic() + args.wait
        while idle_seconds() < args.idle:
            if time.monotonic() >= until:
                print(f"The PC was used {idle_seconds():.0f} seconds ago: nothing was started.")
                return 4
            time.sleep(5)
        if ws.problem():
            print(f"Screen control can't run now: {ws.problem()}.")
            return 2
        folder = Path(tempfile.mkdtemp(prefix="desk-check-"))
        try:
            code = asyncio.run(run(args, folder, report))
        finally:
            for _ in range(10):  # (a browser that was just closed still holds its files)
                shutil.rmtree(folder, ignore_errors=True)
                if not folder.exists():
                    break
                time.sleep(1)
            report["folder_deleted"] = not folder.exists()
    text = json.dumps(report, indent=1, default=str)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
