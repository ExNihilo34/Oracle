"""A quick look at the real app on an Android emulator (run by .github/workflows/android.yml).

It installs the APK, hands it a pairing link for the PC's stand-in (tools/ui_preview.py on the
runner, which the emulator reaches at 10.0.2.2), taps Connect, sends a message, opens Settings and
Projects, and saves a screenshot of each step. It fails when the app crashes or a step's words
never show up.

    python android/tools/emulator_check.py APK OUT_DIR
"""
import re
import subprocess
import sys
import time
from pathlib import Path

PKG = "com.exnihilo34.oracle"


def adb(*args: str, check: bool = True) -> str:
    out = subprocess.run(["adb", *args], capture_output=True, text=True, timeout=120)
    if check and out.returncode != 0:
        raise SystemExit(f"adb {' '.join(args)} failed: {out.stderr or out.stdout}")
    return out.stdout


def screen() -> str:
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml", check=False)
    return adb("shell", "cat", "/sdcard/ui.xml", check=False)


def shot(out: Path, name: str) -> None:
    data = subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, timeout=60).stdout
    (out / f"{name}.png").write_bytes(data)
    print(f"{time.strftime('%H:%M:%S')} screenshot {name}.png ({len(data)} bytes)", flush=True)


def crashed() -> str:
    log = adb("logcat", "-d", "-b", "crash", check=False)
    return log if PKG in log else ""


def find(xml: str, *, text: str | None = None, desc: str | None = None):
    for node in re.findall(r"<node [^>]*>", xml):
        if text is not None and f'text="{text}"' not in node:
            continue
        if desc is not None and f'content-desc="{desc}"' not in node:
            continue
        m = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node)
        if m:
            x1, y1, x2, y2 = map(int, m.groups())
            return (x1 + x2) // 2, (y1 + y2) // 2
    return None


def keyboard_up(seconds: float) -> bool:
    """Wait until the on-screen keyboard is shown (True), or ``seconds`` passed (False)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if "mInputShown=true" in adb("shell", "dumpsys", "input_method", check=False):
            time.sleep(0.5)  # (and the box has the focus)
            return True
        time.sleep(0.5)
    print("The keyboard didn't come up; typing anyway.", flush=True)
    return False


def words_on(xml: str) -> str:
    """The texts and labels on screen with where they are, one per line (for a failure's report)."""
    lines = []
    for node in re.findall(r"<node [^>]*>", xml):
        words = [w for w in re.findall(r'(?:text|content-desc)="([^"]+)"', node)]
        if not words:
            continue
        bounds = re.search(r'bounds="([^"]+)"', node)
        lines.append(f"  {' / '.join(words)}  {bounds.group(1) if bounds else ''}")
    return "\n".join(lines)


def stand_in_log() -> str:
    log = Path("preview.log")
    text = log.read_text(errors="replace")[-3000:] if log.exists() else ""
    devices = adb("devices", check=False)
    if "\tdevice" not in devices:
        return f"{text}\nThe emulator itself has stopped (adb devices:\n{devices})"
    try:
        tail = adb("logcat", "-d", "-s", "Oracle:W", "AndroidRuntime:E", check=False)[-6000:]
    except subprocess.TimeoutExpired:
        tail = "(no answer from the emulator)"
    return f"{text}\nadb devices:\n{devices}\nLast lines of the phone's log:\n{tail}"


def wait_for(words: str, seconds: float = 30) -> str:
    end = time.time() + seconds
    xml = ""
    while time.time() < end:
        problem = crashed()
        if problem:
            raise SystemExit("The app crashed:\n" + problem)
        xml = screen()
        if words in xml:
            return xml
        if "isn&apos;t responding" in xml or "isn't responding" in xml:
            # A slow emulator's own apps (the launcher) can stall just after booting: let them be.
            point = find(xml, text="Wait")
            if point:
                adb("shell", "input", "tap", str(point[0]), str(point[1]))
        time.sleep(1.5)
    raise SystemExit(f'"{words}" never showed up. On screen:\n{words_on(xml)}\nThe stand-in said:\n{stand_in_log()}')


def tap(xml: str, *, text: str | None = None, desc: str | None = None) -> None:
    point = find(xml, text=text, desc=desc)
    for _ in range(5):
        if point is not None or not ("isn&apos;t responding" in xml or "isn't responding" in xml):
            break
        # The emulator's own launcher stalled: let it be, then look again.
        wait = find(xml, text="Wait")
        if wait:
            adb("shell", "input", "tap", str(wait[0]), str(wait[1]))
        time.sleep(2)
        xml = screen()
        point = find(xml, text=text, desc=desc)
    if point is None:
        raise SystemExit(f"Nothing to tap: text={text!r} desc={desc!r}. On screen:\n{words_on(xml)}")
    print(f"{time.strftime('%H:%M:%S')} tap {text or desc!r} at {point[0]},{point[1]}", flush=True)
    adb("shell", "input", "tap", str(point[0]), str(point[1]))


def tap_until(words: str, *, text: str | None = None, desc: str | None = None, tries: int = 3) -> str:
    """Taps something and waits for what it should show; taps again when a slow emulator missed it."""
    for attempt in range(tries):
        time.sleep(1.5)  # let a sliding panel come to rest first
        tap(screen(), text=text, desc=desc)
        try:
            return wait_for(words, 10 if attempt < tries - 1 else 20)
        except SystemExit:
            if attempt == tries - 1:
                raise
            print(f"Tapping {text or desc!r} showed nothing yet; trying again.", flush=True)
    raise AssertionError("unreachable")


def main() -> None:
    apk, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    adb("logcat", "-c", check=False)
    adb("install", "-r", apk)
    for permission in ("android.permission.POST_NOTIFICATIONS", "android.permission.RECORD_AUDIO"):
        adb("shell", "pm", "grant", PKG, permission, check=False)
    adb("shell", "am", "start", "-n", f"{PKG}/.MainActivity", "--es", "pairing", "http://10.0.2.2:18484/#pair=ABCD-EFGH")
    xml = wait_for('text="Connect"', 60)
    time.sleep(1)
    shot(out, "1-connect")
    tap(xml, text="Connect")

    xml = wait_for("Runs privately on your PC.", 60)
    time.sleep(2)
    shot(out, "2-new-chat")

    for _attempt in range(5):
        time.sleep(1.5)
        tap(screen(), desc="Message")
        # Type only once the keyboard is up: text sent before the box has the input focus is
        # dropped (on a slow emulator that can take several seconds after the tap).
        keyboard_up(10)
        # One letter at a time: a busy emulator drops keys of a whole word typed at once
        # ("Hello Oracle" arrived as "Hcle").
        for ch in "Hello Oracle":
            adb("shell", "input", "text", "%s" if ch == " " else ch)
            time.sleep(0.15)
        time.sleep(1.5)
        xml = screen()
        if 'text="Hello Oracle"' not in xml:
            print("The box doesn't say \"Hello Oracle\" yet; clearing it and trying again.", flush=True)
            adb("shell", "input", "keyevent", "123")  # to the end
            adb("shell", "input", "keyevent", *(["67"] * 30))  # Delete
            continue
        adb("shell", "input", "keyevent", "111")  # hide the keyboard (Escape)
        time.sleep(1)
        xml = screen()
        if 'content-desc="Send"' in xml:
            break
        print("The message didn't reach the box yet; trying again.", flush=True)
    tap(xml, desc="Send")
    wait_for("Hello Oracle", 30)
    time.sleep(8)
    shot(out, "3-reply")

    tap_until("Close navigation menu", desc="Chats")
    shot(out, "4-chats")
    tap_until("CONNECTION", desc="Settings")
    time.sleep(1)
    shot(out, "5-settings")
    for _ in range(4):
        adb("shell", "input", "swipe", "540", "1800", "540", "600", "300")
        time.sleep(1)
    wait_for("UPDATES FOR THIS APP", 10)
    shot(out, "6-settings-updates")
    adb("shell", "input", "keyevent", "4")  # Back
    time.sleep(2)

    tap_until("Close navigation menu", desc="Chats")
    tap_until("New project", text="Projects")
    time.sleep(2)
    shot(out, "7-projects")
    adb("shell", "input", "keyevent", "4")
    time.sleep(2)

    problem = crashed()
    if problem:
        raise SystemExit("The app crashed:\n" + problem)
    print("The app connected, sent a message and opened Settings and Projects without crashing.")


if __name__ == "__main__":
    main()
