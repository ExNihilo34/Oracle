"""The parts of Mac screen control that need no Mac: keys, programs, the backend choice."""

from __future__ import annotations

import pytest

from oracle import macscreen, screen
from oracle.screen import VK_CONTROL, VK_F12, VK_LWIN, VK_MENU, VK_RETURN, VK_SHIFT, ScreenError


def test_ctrl_is_command_alt_is_option():
    codes, flags = macscreen.mac_keys([VK_CONTROL, ord("C")])
    assert codes == [0x37, 0x08]
    assert flags == 1 << 20  # Command
    codes, flags = macscreen.mac_keys([VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RETURN])
    assert codes == [0x37, 0x3A, 0x38, 0x3B, 0x24]
    assert flags == (1 << 20) | (1 << 19) | (1 << 17) | (1 << 18)
    assert macscreen.mac_keys([VK_F12]) == ([0x6F], 0)


def test_a_key_the_mac_lacks_is_refused():
    with pytest.raises(ScreenError):
        macscreen.mac_keys([0x2C])  # Print Screen


def test_find_mac_apps_skips_blocked_and_non_apps(tmp_path):
    for name in ("Safari.app", "Terminal.app", "Notes.app", "readme.txt", "Keychain Access.app"):
        p = tmp_path / name
        if name.endswith(".app"):
            p.mkdir()
        else:
            p.write_text("")
    assert macscreen.find_mac_apps((tmp_path,)) == {"Notes": str(tmp_path / "Notes.app"),
                                                     "Safari": str(tmp_path / "Safari.app")}


def test_mac_admin_apps_are_blocked_for_screen_control():
    for name in ("terminal", "system settings", "keychain access", "activity monitor"):
        assert name in screen.BLOCKED


def test_the_mac_gets_the_mac_backend(monkeypatch):
    monkeypatch.setattr(screen.sys, "platform", "darwin")
    backend = screen.make_backend({})
    assert isinstance(backend, macscreen.MacScreen)


def test_open_app_refuses_anything_but_an_app_folder(tmp_path):
    s = macscreen.MacScreen()
    s._halted = False
    with pytest.raises(ScreenError):
        s.open_app(str(tmp_path / "x.txt"))
    term = tmp_path / "Terminal.app"
    term.mkdir()
    with pytest.raises(ScreenError):
        s.open_app(str(term))


def test_what_a_mac_browser_shows():
    def get(element, name):
        return element.get(name)

    def page(url, *kids):
        return {"AXRole": "AXWebArea", "AXURL": url, "AXChildren": list(kids)}

    find = macscreen.find_mac_address
    bar = {"AXRole": "AXToolbar", "AXChildren": [{"AXRole": "AXTextField", "AXValue": "weather"}]}
    assert find({"AXDocument": "https://kraken.com/"}, get) == "https://kraken.com/"
    assert find({"AXChildren": [bar, page("https://robinhood.com/")]}, get) == "https://robinhood.com/\nweather"
    assert find({"AXDocument": "https://a.org/", "AXChildren": [page("https://b.org/", {"AXChildren": [page("https://c.org/")]})]}, get) == \
        "https://a.org/\nhttps://b.org/\nhttps://c.org/"  # (side by side, and a frame)
    assert find({"AXChildren": [bar]}, get) is None and find({"AXChildren": [page("https://a.org/"), page("")]}, get) is None
    assert find({"AXChildren": [page("https://a.org/"), *[{}] * 2_000]}, get) is None
    frame = {"AXParent": {**page("https://c.org/"), "AXParent": page("https://a.org/")}}
    assert macscreen.mac_pages_around(frame, get) == {"https://a.org/", "https://c.org/"}
    assert macscreen.mac_pages_around(None, get) is None
    assert macscreen.mac_pages_around({"AXParent": {**page(""), "AXParent": page("https://a.org/")}}, get) is None


def test_which_window_of_a_mac_program():
    win = screen.WindowInfo(5, title="News", rect=(0, 0, 800, 600))
    here, there = (0, 1, 800, 600), (50, 50, 800, 600)
    assert macscreen.the_window(win, [("a", "News", there), ("b", "Other", here)]) == "b"
    assert macscreen.the_window(win, [("a", "News", here), ("b", "Other", here)]) == "a"
    assert macscreen.the_window(win, [("a", "News", here), ("b", "News", here)]) is None
    assert macscreen.the_window(win, [("a", "News", there)]) is None


def test_what_is_under_the_pointer_on_a_mac():
    def get(element, name):
        return element.get(name)

    find, thing = macscreen.find_mac_thing, screen.Thing
    dock = {"AXRole": "AXDockItem", "AXTitle": "Notes", "AXURL": "file:///Applications/My%20Notes.app/"}
    assert find(dock, get) == thing("Notes", ("/Applications/My Notes.app",))
    assert find({"AXRole": "AXImage", "AXParent": {"AXURL": "file:///Users/x/a.txt", "AXFilename": "a.txt"}}, get) == thing("a.txt", ("/Users/x/a.txt",))
    assert find({"AXRole": "AXMenuItem", "AXTitle": "Open"}, get) == thing("Open", menu=True)
    assert find({"AXRole": "AXDockItem", "AXTitle": "Trash"}, get) is None
