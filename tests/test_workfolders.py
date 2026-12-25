"""Folders the model may work in (Oracle 2.4): oracle.workfolders (the folder list, where a path
the model writes leads, text files, the history that makes undo possible, the questions) and the
tools of oracle.tools.folders over real files."""

from __future__ import annotations

import asyncio
import codecs
import json
import os
import re
import shutil
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from oracle import workfolders as wf
from oracle.extract import Extracted
from oracle.schema import NotFound, UserError
from oracle.tools import prompt as texts
from oracle.tools.folders import FolderKit, make_folder_tools
from tests.fakes_tools import tool_context

ENV: dict[str, str] = {}  # no Windows folders in the tests' environment


@pytest.fixture
def tmp_path(tmp_path: Path) -> Iterator[Path]:
    """The tests' folders, outside every system folder. On a Mac pytest puts its own under
    /var/folders, and /var is a system folder that can't be shared, so there (and wherever else
    that happens) they get a folder of their own in /tmp instead."""
    real = os.path.realpath(tmp_path)
    if not any(wf.is_inside(real, os.path.realpath(s)) for s in wf._system_folders(ENV)):
        yield tmp_path
        return
    own = Path(tempfile.mkdtemp(prefix="oracle-folders-", dir="/tmp")).resolve()
    try:
        yield own
    finally:
        shutil.rmtree(own, ignore_errors=True)


def _store(tmp_path: Path, **kw) -> wf.FolderStore:
    return wf.FolderStore(tmp_path / "data" / "folders.json", protected=[str(tmp_path / "data")],
                          home=str(tmp_path / "home"), environ=ENV, **kw)


@pytest.fixture
def place(tmp_path: Path) -> Path:
    root = tmp_path / "home" / "Notes"
    (root / "2026").mkdir(parents=True)
    (root / "todo.txt").write_bytes(b"milk\nbread\neggs\n")  # (bytes: the same size on Windows)
    (root / "2026" / "plan.md").write_text("# Plan\nVisit the coast in June.\n", encoding="utf-8")
    (tmp_path / "data").mkdir()
    return root


# ---------------------------------------------------------------------------
# Which folders may be shared
# ---------------------------------------------------------------------------


def test_a_folder_that_may_be_shared(place: Path, tmp_path: Path):
    assert wf.folder_problem(str(place), protected=[str(tmp_path / "data")], home=str(tmp_path / "home"),
                             environ=ENV) == ""


@pytest.mark.parametrize("which, why", [
    ("home", wf.MSG_HOME), ("data", wf.MSG_ORACLE), ("data/chats", wf.MSG_ORACLE), ("missing", wf.MSG_NOT_A_FOLDER),
    ("file", wf.MSG_NOT_A_FOLDER), ("relative", wf.MSG_NOT_ABSOLUTE), ("parent of home", wf.MSG_HOME),
    ("drive", wf.MSG_DRIVE), ("system", wf.MSG_SYSTEM), ("holds data", wf.MSG_ORACLE)])
def test_folders_that_may_not_be_shared(place: Path, tmp_path: Path, which: str, why: str):
    (tmp_path / "data" / "chats").mkdir()
    (tmp_path / "f.txt").write_text("x")
    system = tmp_path / "Windows"
    system.mkdir()
    paths = {"home": str(tmp_path / "home"), "data": str(tmp_path / "data"),
             "data/chats": str(tmp_path / "data" / "chats"), "missing": str(tmp_path / "nope"),
             "file": str(tmp_path / "f.txt"), "relative": "Notes", "parent of home": str(tmp_path),
             "drive": os.path.abspath(os.sep), "system": str(system / "System32"),
             "holds data": str(tmp_path)}
    (system / "System32").mkdir()
    home = str(tmp_path / "home") if which != "holds data" else "/no/such/home"
    environ = {"SystemRoot": str(system)} if which != "holds data" else {}
    assert wf.folder_problem(paths[which], protected=[str(tmp_path / "data")], home=home, environ=environ) == why


def test_the_folder_list(place: Path, tmp_path: Path):
    changes = []
    store = _store(tmp_path, on_change=lambda: changes.append(1))
    notes = store.add(str(place), "edit")
    assert notes["name"] == "Notes" and notes["access"] == "edit" and notes["exists"] is True
    other = tmp_path / "home" / "Work" / "Notes"
    other.mkdir(parents=True)
    second = store.add(str(other), "read")
    assert second["name"] == "Notes 2"  # (names are how the model writes paths: never twice)
    with pytest.raises(UserError) as exc:
        store.add(str(place) + os.sep)
    assert exc.value.status == 409 and exc.value.message == wf.MSG_ALREADY
    with pytest.raises(UserError, match="read"):
        store.add(str(other), "write")
    assert store.update(second["id"], name="Work notes")["name"] == "Work notes"
    with pytest.raises(UserError, match="already has this name"):
        store.update(second["id"], name="notes")
    store.update(notes["id"], access="read")
    # It is kept on disk, and read again.
    again = _store(tmp_path)
    assert [(f["name"], f["access"]) for f in again.list()] == [("Notes", "read"), ("Work notes", "read")]
    again.remove(notes["id"])
    with pytest.raises(NotFound):
        again.get(notes["id"])
    assert len(changes) == 4  # (the second list is another store)


def test_a_project_and_a_chat_use_their_folders(place: Path, tmp_path: Path):
    store = _store(tmp_path)
    a = store.add(str(place), "edit")
    other = tmp_path / "home" / "Recipes"
    other.mkdir()
    b = store.add(str(other))
    assert store.set_project("abcdef12", [b["id"]]) == [b["id"]]
    assert [f["name"] for f in store.in_use({"folders": [a["id"]], "projectId": "abcdef12"})] == ["Notes", "Recipes"]
    assert [f["name"] for f in store.in_use({"projectId": "abcdef12"})] == ["Recipes"]
    assert store.in_use({"folders": ["000000000000"]}) == []  # (a folder that was removed)
    with pytest.raises(NotFound):
        store.clean_ids(["000000000000"])
    with pytest.raises(UserError):
        store.clean_ids("nope")
    store.forget_project("abcdef12")
    assert store.for_project("abcdef12") == []


def test_too_many_folders(place: Path, tmp_path: Path):
    store = _store(tmp_path)
    for n in range(wf.MAX_FOLDERS):
        folder = place / f"f{n}"
        folder.mkdir()
        store.add(str(folder))
    (place / "one more").mkdir()
    with pytest.raises(UserError, match="up to 20"):
        store.add(str(place / "one more"))


def test_a_damaged_list_starts_empty(tmp_path: Path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "folders.json").write_text("{nope", encoding="utf-8")
    assert _store(tmp_path).list() == []


# ---------------------------------------------------------------------------
# Paths the model writes
# ---------------------------------------------------------------------------


def _folders(place: Path, access: str = "edit") -> list[dict]:
    return [{"id": "aaaaaaaaaaaa", "name": "Notes", "path": str(place), "access": access}]


def test_paths_the_model_writes(place: Path, tmp_path: Path):
    folders = _folders(place)
    assert wf.locate(folders, "Notes/todo.txt").path == str(place / "todo.txt")
    assert wf.locate(folders, "notes\\2026\\plan.md").shown == "Notes/2026/plan.md"
    assert wf.locate(folders, "todo.txt").path == str(place / "todo.txt")  # (one folder: inside it)
    assert wf.locate(folders, str(place / "2026")).parts == ("2026",)
    assert wf.locate(folders, "").is_root and wf.locate(folders, "Notes/").is_root
    assert wf.locate(folders, "Notes/new/idea.txt").path == str(place / "new" / "idea.txt")  # (may not exist yet)
    two = folders + [{"id": "bbbbbbbbbbbb", "name": "Recipes", "path": str(tmp_path), "access": "read"}]
    with pytest.raises(wf.FolderError, match="Start the path with the name of a folder: Notes, Recipes"):
        wf.locate(two, "todo.txt")


@pytest.mark.parametrize("raw, words", [
    ("Notes/../secret.txt", "can't go up"), ("Notes/a.txt:hidden", "can't be a file name"),
    ("Notes/CON.txt", "Windows keeps for itself"), ("Notes/name.", "can't end with a space or a dot"),
    ("Notes/a\x07b", "can't be used"), ("/etc/passwd", "outside the folders"),
])
def test_paths_that_are_refused(place: Path, raw: str, words: str):
    with pytest.raises(wf.FolderError, match=re.escape(words)):
        wf.locate(_folders(place), raw)


@pytest.mark.skipif(sys.platform == "win32", reason="links need rights on Windows")
def test_a_link_out_of_the_folder_is_refused(place: Path, tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret")
    os.symlink(outside, place / "door")
    with pytest.raises(wf.FolderError, match="leads outside the folder"):
        wf.locate(_folders(place), "Notes/door/secret.txt")


# ---------------------------------------------------------------------------
# Text files are written back the way they were
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("data, encoding, newline", [
    (b"a\r\nb\r\n", "utf-8", "\r\n"), (codecs.BOM_UTF8 + b"a\nb\n", "utf-8-sig", "\n"),
    ("a\r\nb\r\n".encode("utf-16"), "utf-16", "\r\n"), ("caf\xe9\n".encode("cp1252"), "cp1252", "\n"),
])
def test_text_files_keep_their_encoding_and_line_endings(data: bytes, encoding: str, newline: str):
    found = wf.decode_bytes(data)
    assert found is not None and found.encoding == encoding and found.newline == newline
    assert "\r" not in found.text
    assert wf.encode_text(found.text, found) == data


def test_a_new_character_makes_an_old_code_page_file_utf8():
    found = wf.decode_bytes("caf\xe9\n".encode("cp1252"))
    assert wf.encode_text("café ✓\n", found) == "café ✓\n".encode()


def test_binary_is_not_text():
    assert wf.decode_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"\x00" * 50 + bytes(range(256))) is None


def test_the_diff_says_what_changes():
    diff = wf.unified_diff("milk\nbread\n", "oat milk\nbread\n", "Notes/todo.txt")
    assert diff.splitlines()[:5] == ["--- Notes/todo.txt (before)", "+++ Notes/todo.txt (after)", "@@ -1,2 +1,2 @@",
                                     "-milk", "+oat milk"]
    assert wf.unified_diff("same", "same", "x") == ""
    long = wf.unified_diff("", "\n".join(str(n) for n in range(5000)), "x")
    assert len(long) <= wf.MAX_DIFF_CHARS + 40 and long.endswith("more lines")


# ---------------------------------------------------------------------------
# History and undo
# ---------------------------------------------------------------------------


def test_every_kind_of_change_can_be_undone(place: Path, tmp_path: Path):
    history = wf.History(tmp_path / "data" / "folder-history")
    folder = _folders(place)[0]
    roots = [str(place)]
    todo = str(place / "todo.txt")
    # A change
    change = history.keep("change", folder=folder, path=todo, shown="Notes/todo.txt", chat_id="c0ffee00")
    Path(todo).write_text("oat milk\n", encoding="utf-8")
    history.done(change, after_digest=wf.file_digest(todo))
    assert history.undo(change, roots)["undone"] is True
    assert Path(todo).read_text(encoding="utf-8") == "milk\nbread\neggs\n"
    with pytest.raises(UserError, match="already undone"):
        history.undo(change, roots)
    # A new file
    new = str(place / "new.txt")
    change = history.keep("create", folder=folder, path=new, shown="Notes/new.txt")
    Path(new).write_text("hello", encoding="utf-8")
    history.done(change, after_digest=wf.file_digest(new))
    history.undo(change, roots)
    assert not os.path.exists(new)
    # A delete (the file is moved into the history, and back)
    change = history.keep("delete", folder=folder, path=str(place / "2026"), shown="Notes/2026", move_original=True)
    history.done(change)
    assert not (place / "2026").exists()
    history.undo(change, roots)
    assert (place / "2026" / "plan.md").read_text(encoding="utf-8").startswith("# Plan")
    # A move
    dst = str(place / "Done" / "todo.txt")
    change = history.keep("move", folder=folder, path=todo, shown="Notes/todo.txt", to=dst, to_shown="Notes/Done/todo.txt")
    os.makedirs(os.path.dirname(dst))
    os.replace(todo, dst)
    history.done(change, after_digest=wf.file_digest(dst))
    history.undo(change, roots)
    assert os.path.exists(todo) and not os.path.exists(dst)


def test_undo_never_overwrites_a_later_change(place: Path, tmp_path: Path):
    history = wf.History(tmp_path / "data" / "folder-history")
    todo = str(place / "todo.txt")
    change = history.keep("change", folder=_folders(place)[0], path=todo, shown="Notes/todo.txt")
    Path(todo).write_text("oat milk\n", encoding="utf-8")
    history.done(change, after_digest=wf.file_digest(todo))
    Path(todo).write_text("the person typed this\n", encoding="utf-8")
    with pytest.raises(UserError, match="changed again after this"):
        history.undo(change, [str(place)])
    assert Path(todo).read_text(encoding="utf-8") == "the person typed this\n"
    with pytest.raises(UserError, match="isn't in Oracle's list"):
        history.undo(change, [str(tmp_path / "elsewhere")])
    with pytest.raises(NotFound):
        history.undo("../../etc", [str(place)])


def test_old_changes_are_forgotten(place: Path, tmp_path: Path):
    now = [time.time()]
    history = wf.History(tmp_path / "data" / "folder-history", clock=lambda: now[0])
    change = history.keep("change", folder=_folders(place)[0], path=str(place / "todo.txt"), shown="Notes/todo.txt")
    history.done(change)
    assert history.clean() == 0
    now[0] += wf.KEEP_DAYS * 86400 + 1
    assert history.clean() == 1
    with pytest.raises(NotFound):
        history.info(change)


# ---------------------------------------------------------------------------
# Questions
# ---------------------------------------------------------------------------


async def test_questions_and_their_answers():
    asks = wf.Asks()
    task = asyncio.ensure_future(asks.ask("c0ffee00", "s1", "run1"))
    await asyncio.sleep(0)
    assert asks.waiting("c0ffee00") == ["s1"]
    assert asks.answer("c0ffee00", "s2", "allow") is False
    assert asks.answer("c0ffee00", "s1", "allow-all") is True
    assert await task == "allow"
    assert asks.answer("c0ffee00", "s1", "allow") is False  # (answered already)
    assert await asks.ask("c0ffee00", "s3", "run1") == "allow"  # "Allow all" holds for the reply ...
    task = asyncio.ensure_future(asks.ask("c0ffee00", "s1", "run2"))  # ... and not for the next one
    await asyncio.sleep(0)
    asks.answer("c0ffee00", "s1", "deny")
    assert await task == "deny"


async def test_a_question_waits_for_as_long_as_it_takes(monkeypatch):
    """The owner's standing requirement 6: a permission that is asked for never times out."""
    asks = wf.Asks()
    task = asyncio.ensure_future(asks.ask("c0ffee00", "s1", "run1"))
    await asyncio.sleep(0)
    loop = asyncio.get_running_loop()
    now = loop.time
    monkeypatch.setattr(loop, "time", lambda: now() + 7 * 24 * 3600)  # (a week passes: every timer is due)
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done() and asks.waiting("c0ffee00") == ["s1"]
    assert asks.answer("c0ffee00", "s1", "allow") and await task == "allow"


async def test_a_stopped_reply_ends_its_question():
    asks = wf.Asks()
    task = asyncio.ensure_future(asks.ask("c0ffee00", "s1", "run1"))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert asks.waiting("c0ffee00") == [] and not asks.answer("c0ffee00", "s1", "allow")


async def test_an_answer_for_another_question_answers_nothing():
    asks = wf.Asks()
    name = wf.new_ask_id()
    assert len(name) == 16 and name != wf.new_ask_id()
    task = asyncio.ensure_future(asks.ask("c0ffee00", "s1", "run1", ask_id=name))
    await asyncio.sleep(0)
    assert asks.answer("c0ffee00", "s1", "allow", wf.new_ask_id()) is False  # a late answer to an earlier question
    assert asks.waiting("c0ffee00") == ["s1"]
    assert asks.answer("c0ffee00", "s1", "allow") is True  # (an app before 2.6 sends no name)
    assert await task == "allow"
    task = asyncio.ensure_future(asks.ask("c0ffee00", "s1", "run2", once=True, ask_id=name))
    await asyncio.sleep(0)
    assert asks.answer("c0ffee00", "s1", "allow") is False  # ... which is not enough to run a program
    assert asks.answer("c0ffee00", "s1", "deny", name) is True
    assert await task == "deny"


# ---------------------------------------------------------------------------
# The tools
# ---------------------------------------------------------------------------


async def _reader(source: Path, kind: str) -> Extracted:
    return Extracted(f"[page 1]\nText of a {kind} file.", 1, False, "ready", "")


def _kit(place: Path, tmp_path: Path, access: str = "edit", ask_mode: str = "changes") -> FolderKit:
    return FolderKit(folders=_folders(place, access), history=wf.History(tmp_path / "data" / "folder-history"),
                     asks=wf.Asks(), ask_mode=ask_mode, temp_dir=tmp_path / "data" / "tmp", extract=_reader)


def _tools(kit: FolderKit) -> dict:
    return {t.spec.name: t for t in make_folder_tools(kit)}


def _answering(kit: FolderKit, answer: str):
    """A ToolContext whose questions are answered at once with ``answer``."""
    def update(**fields):
        ctx.steps.append(fields)
        if fields.get("status") == "waiting":
            asyncio.get_running_loop().call_soon(kit.asks.answer, ctx.chat_id, "s1", answer)

    ctx = tool_context(update_step=lambda **f: update(**f))
    ctx.steps = []  # type: ignore[attr-defined]
    ctx.step_id = "s1"
    return ctx


def test_read_only_folders_get_only_the_tools_that_look(place: Path, tmp_path: Path):
    assert list(_tools(_kit(place, tmp_path, "read"))) == ["list_folder", "find_in_folder", "open_file"]
    assert list(_tools(_kit(place, tmp_path))) == ["list_folder", "find_in_folder", "open_file", "write_file",
                                                   "edit_file", "move_file", "delete_file"]
    for tool in _tools(_kit(place, tmp_path)).values():
        assert tool.spec.kind == "folder"
        assert len(tool.spec.description) < 140
        assert tool.spec.name in texts._EXAMPLES


async def test_list_find_and_open(place: Path, tmp_path: Path):
    tools = _tools(_kit(place, tmp_path))
    listed = await tools["list_folder"].run({"path": "Notes"}, tool_context())
    assert listed.ok and "<<file content" in listed.text
    assert "Notes/  (2 items, read and edit)\n2026/\ntodo.txt  16 B  " in listed.text
    found = await tools["find_in_folder"].run({"query": "coast"}, tool_context())
    assert "Notes/2026/plan.md, line 2: Visit the coast in June." in found.text
    names = await tools["find_in_folder"].run({"query": "*.md"}, tool_context())
    assert "Notes/2026/plan.md" in names.text and names.summary == "1 match"
    opened = await tools["open_file"].run({"path": "Notes/todo.txt"}, tool_context())
    assert opened.ok and "Notes/todo.txt\nmilk\nbread\neggs" in opened.text and opened.summary == "Whole file"
    missing = await tools["open_file"].run({"path": "Notes/nope.txt"}, tool_context())
    assert not missing.ok and "There is no file Notes/nope.txt" in missing.text


async def test_long_files_come_in_parts_and_documents_are_read(place: Path, tmp_path: Path):
    (place / "long.txt").write_text("".join(f"line {n}\n" for n in range(3000)), encoding="utf-8")
    tools = _tools(_kit(place, tmp_path))
    first = await tools["open_file"].run({"path": "Notes/long.txt"}, tool_context(n_ctx=8192))
    assert first.summary.startswith("Part 1 of ") and "Read part 2 only if you need it" in first.text
    second = await tools["open_file"].run({"path": "Notes/long.txt", "part": 2}, tool_context(n_ctx=8192))
    assert second.summary.startswith("Part 2 of ")
    (place / "offer.pdf").write_bytes(b"%PDF-1.4 something")
    pdf = await tools["open_file"].run({"path": "Notes/offer.pdf"}, tool_context())
    assert pdf.ok and "Text of a pdf file." in pdf.text
    assert not list((tmp_path / "data" / "tmp").iterdir())  # (the copy it read is gone)
    assert sorted(os.listdir(place)) == ["2026", "long.txt", "offer.pdf", "todo.txt"]  # (nothing left in the folder)


async def test_a_new_file_is_made_without_a_question(place: Path, tmp_path: Path):
    kit = _kit(place, tmp_path)
    ctx = tool_context()
    result = await _tools(kit)["write_file"].run({"path": "Notes/ideas/new.md", "content": "Idea\n"}, ctx)
    assert result.ok and result.summary == "New file" and result.step["change"]
    assert (place / "ideas" / "new.md").read_text(encoding="utf-8").replace("\r\n", "\n") == "Idea\n"
    assert all(s.get("status") != "waiting" for s in ctx.steps)


async def test_changing_a_file_asks_first(place: Path, tmp_path: Path):
    kit = _kit(place, tmp_path)
    ctx = _answering(kit, "deny")
    result = await _tools(kit)["edit_file"].run({"path": "Notes/todo.txt", "old_text": "milk", "new_text": "oat milk"},
                                                 ctx)
    assert result.refused and "said no" in result.text
    assert ctx.steps[0]["status"] == "waiting" and ctx.steps[0]["ask"] == "Change Notes/todo.txt?"
    assert "+oat milk" in ctx.steps[0]["diff"]
    assert (place / "todo.txt").read_text(encoding="utf-8") == "milk\nbread\neggs\n"
    ctx = _answering(kit, "allow")
    result = await _tools(kit)["edit_file"].run({"path": "Notes/todo.txt", "old_text": "milk", "new_text": "oat milk"},
                                                 ctx)
    assert result.ok and result.text == "Done: changed Notes/todo.txt (1 place)."
    assert (place / "todo.txt").read_text(encoding="utf-8") == "oat milk\nbread\neggs\n"
    assert "-milk\n+oat milk" in result.step["diff"]
    kit.history.undo(result.step["change"], [str(place)])
    assert (place / "todo.txt").read_text(encoding="utf-8") == "milk\nbread\neggs\n"


async def test_a_question_names_the_whole_place_when_the_model_left_the_folder_out(place: Path, tmp_path: Path):
    (place / "old").mkdir()
    for name, args, shown in (
            ("edit_file", {"path": "todo.txt", "old_text": "milk", "new_text": "oat milk"}, "Notes/todo.txt"),
            ("move_file", {"path": "todo.txt", "to": "old/todo.txt"}, "Notes/todo.txt → Notes/old/todo.txt"),
            ("delete_file", {"path": "todo.txt"}, "Notes/todo.txt")):
        ctx = _answering(kit := _kit(place, tmp_path), "deny")
        assert (await _tools(kit)[name].run(args, ctx)).refused
        assert ctx.steps[0]["status"] == "waiting" and ctx.steps[0]["detail"] == shown


async def test_edit_file_says_what_went_wrong(place: Path, tmp_path: Path):
    (place / "list.txt").write_text("a\na\n", encoding="utf-8")
    edit = _tools(_kit(place, tmp_path))["edit_file"]
    missing = await edit.run({"path": "Notes/todo.txt", "old_text": "butter", "new_text": "x"}, tool_context())
    assert missing.invalid and "old_text isn't in Notes/todo.txt" in missing.text
    twice = await edit.run({"path": "Notes/list.txt", "old_text": "a", "new_text": "b"}, tool_context())
    assert twice.invalid and "2 times" in twice.text


async def test_the_setting_deletes_only_asks_before_deleting(place: Path, tmp_path: Path):
    kit = _kit(place, tmp_path, ask_mode="deletes")
    ctx = tool_context()
    result = await _tools(kit)["write_file"].run({"path": "Notes/todo.txt", "content": "new list\n"}, ctx)
    assert result.ok and not ctx.steps
    ctx = _answering(kit, "allow")
    result = await _tools(kit)["delete_file"].run({"path": "Notes/2026"}, ctx)
    assert result.ok and ctx.steps[0]["ask"] == "Delete the folder Notes/2026 and the 1 file in it?"
    assert not (place / "2026").exists()


async def test_allow_all_holds_for_the_rest_of_the_reply(place: Path, tmp_path: Path):
    kit = _kit(place, tmp_path)
    tools = _tools(kit)
    ctx = _answering(kit, "allow-all")
    assert (await tools["move_file"].run({"path": "Notes/todo.txt", "to": "Notes/2026"}, ctx)).ok
    assert (place / "2026" / "todo.txt").exists()
    asked = len([s for s in ctx.steps if s.get("status") == "waiting"])
    assert (await tools["delete_file"].run({"path": "Notes/2026/plan.md"}, ctx)).ok
    assert len([s for s in ctx.steps if s.get("status") == "waiting"]) == asked == 1


async def test_a_read_only_folder_is_never_changed(place: Path, tmp_path: Path):
    kit = _kit(place, tmp_path, "read")
    write = WriteFileToolFor(kit)
    result = await write.run({"path": "Notes/x.txt", "content": "x"}, tool_context())
    assert not result.ok and "shared for reading only" in result.text
    assert not (place / "x.txt").exists()


def WriteFileToolFor(kit: FolderKit):  # noqa: N802 - the tool, even where it isn't offered
    from oracle.tools.folders import WriteFileTool

    return WriteFileTool(kit)


async def test_nothing_is_put_on_top_of_a_file_and_roots_stay(place: Path, tmp_path: Path):
    (place / "a.txt").write_text("a")
    tools = _tools(_kit(place, tmp_path))
    moved = await tools["move_file"].run({"path": "Notes/a.txt", "to": "Notes/todo.txt"}, tool_context())
    assert not moved.ok and "already something called Notes/todo.txt" in moved.text
    gone = await tools["delete_file"].run({"path": "Notes"}, tool_context())
    assert not gone.ok and "whole shared folder" in gone.text


@pytest.mark.parametrize("tool, args", [("delete_file", {"path": "Notes/todo.txt"}),
                                        ("move_file", {"path": "Notes/todo.txt", "to": "Notes/new.txt"})])
async def test_a_late_yes_does_not_reach_what_changed_meanwhile(place: Path, tmp_path: Path, tool: str, args: dict):
    kit = _kit(place, tmp_path)
    ctx = tool_context()
    ctx.step_id = "s1"
    task = asyncio.ensure_future(_tools(kit)[tool].run(args, ctx))
    for _ in range(400):
        if kit.asks.waiting(ctx.chat_id):
            break
        await asyncio.sleep(0.005)
    changed = place / ("todo.txt" if tool == "delete_file" else "new.txt")
    changed.write_text("written while the question waited", encoding="utf-8")
    assert kit.asks.answer(ctx.chat_id, "s1", "allow", kit.asks._waiting[(ctx.chat_id, "s1")].ask_id)
    result = await task
    assert not result.ok and (place / "todo.txt").exists()
    assert changed.read_text(encoding="utf-8") == "written while the question waited"


async def test_nothing_is_deleted_while_nobody_answers(place: Path, tmp_path: Path):
    kit = _kit(place, tmp_path)
    ctx = tool_context()
    ctx.step_id = "s1"
    task = asyncio.ensure_future(_tools(kit)["delete_file"].run({"path": "Notes/todo.txt"}, ctx))
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(asyncio.shield(task), 0.2)
    assert (place / "todo.txt").exists() and kit.asks.waiting(ctx.chat_id) == ["s1"]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (place / "todo.txt").exists()


def test_the_tools_section_and_the_summary():
    section = texts.tools_section(today=__import__("datetime").date(2026, 12, 9), web=False, screen=False,
                                  folders=[{"name": "Notes", "access": "edit"}, {"name": "Recipes", "access": "read"}])
    assert "- Notes (read and edit)\n- Recipes (read only)" in section
    assert "like Notes/notes.txt" in section and "edit_file" in section
    read_only = texts.tools_section(today=__import__("datetime").date(2026, 12, 9), web=False, screen=False,
                                    folders=[{"name": "Recipes", "access": "read"}])
    assert "edit_file" not in read_only
    steps = [{"kind": "folder", "tool": "open_file", "status": "done"},
             {"kind": "folder", "tool": "edit_file", "status": "done", "change": "a"},
             {"kind": "folder", "tool": "write_file", "status": "done", "change": "b"},
             {"kind": "folder", "tool": "delete_file", "status": "refused"}]
    assert texts.steps_summary(steps, 0) == "Looked in your folders · Changed 2 files"


def test_the_history_keeps_its_notes_as_json(place: Path, tmp_path: Path):
    history = wf.History(tmp_path / "h")
    change = history.keep("create", folder=_folders(place)[0], path=str(place / "n.txt"), shown="Notes/n.txt")
    meta = json.loads((tmp_path / "h" / change / "change.json").read_text(encoding="utf-8"))
    assert meta["kind"] == "create" and meta["shown"] == "Notes/n.txt" and meta["undone"] is False
