"""Oracle 3.5: the shared folder, with two real Oracles in this process (the Mac mini, the home,
and the PC, which shows the Mac mini's chats), each with its gateway; the PC's mirror reaches the
Mac mini's gateway through the Mac mini's gate, as in tests/test_sync_app.py."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

import pytest

from oracle import sharedfolder as shared_mod
from tests.test_app import make_app, wait_for  # noqa: F401 (make_app: the fixture)
from tests.test_sync_app import pair, show_the_mac_minis_chats  # noqa: F401 (pair: the fixture)
from tests.test_workfolders import tmp_path  # noqa: F401 (folders outside system folders, also on a Mac)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
async def linked(pair, tmp_path):  # noqa: F811
    mac, pc = pair.mac, pair.pc
    mac_dir, pc_dir = tmp_path / "mac" / "Oracle Shared", tmp_path / "pc" / "Oracle Shared"
    mac_dir.parent.mkdir()
    pc_dir.parent.mkdir()
    await mac.update_settings({"sharedFolder": True, "sharedFolderPath": str(mac_dir)})
    port, token = await mac._home_for_machine(pair.user)
    show_the_mac_minis_chats(pc, port, token)
    await wait_for(lambda: pc.sync.link() is not None)
    await pc.update_settings({"sharedFolder": True, "sharedFolderPath": str(pc_dir)})
    yield pair, mac_dir, pc_dir
    await pc.mirror.close()
    await mac.mirror.close()
    await pc.sync.close()
    if pair.user.home_device:  # (ends the Mac mini's live events to the PC at once, not after 20 s)
        await mac.gateway.auth.devices.revoke(pair.user.home_device)
        mac._emit()  # (a stream notices the revoked device with its next event)


async def test_files_go_both_ways_and_the_home_keeps_them_as_a_work_folder(linked) -> None:
    two, mac_dir, pc_dir = linked
    mac, pc = two.mac, two.pc
    # On the Mac mini (the home), the folder is one of the model's work folders, "Shared".
    shared = [f for f in mac.folder_store.list() if f["name"] == "Shared"]
    assert shared and shared[0]["access"] == "edit" and Path(shared[0]["path"]) == mac_dir
    assert not [f for f in pc.folder_store.list() if f["name"] == "Shared"]  # (the PC's chats are the Mac's)

    (mac_dir / "Notes").mkdir()
    (mac_dir / "Notes" / "plan.md").write_text("# Plan\n", encoding="utf-8")
    (pc_dir / "photo.bin").write_bytes(os.urandom(shared_mod.CHUNK + 1234))  # (two pieces)
    (pc_dir / ".DS_Store").write_bytes(b"x")  # (never shared)
    (pc_dir / "draft.tmp").write_bytes(b"x")
    await pc.mirror.run_once()

    assert (pc_dir / "Notes" / "plan.md").read_text(encoding="utf-8") == "# Plan\n"
    assert (mac_dir / "photo.bin").read_bytes() == (pc_dir / "photo.bin").read_bytes()
    assert not (mac_dir / ".DS_Store").exists() and not (mac_dir / "draft.tmp").exists()
    assert not (mac_dir / ".oracle-uploads").exists() or not list((mac_dir / ".oracle-uploads").iterdir())
    view = pc.mirror.view()
    assert view["state"] == "ok" and view["files"] == 2 and view["home"] == "Mac mini", view

    # The home's page says who keeps a copy; the PC's says it is in step.
    home = await mac.shared_view()
    assert home["role"] == "home" and home["files"] == 2
    assert [c["name"] for c in home["copiedBy"]] == ["Gaming PC (Oracle)"]
    mine = await pc.shared_view()
    assert mine["role"] == "copy" and mine["mirror"]["state"] == "ok"

    # A change on either side goes over; nothing changed means nothing copied.
    moved = pc.mirror.moved
    await pc.mirror.run_once()
    assert pc.mirror.moved == moved
    (mac_dir / "Notes" / "plan.md").write_text("# Plan\n- step one\n", encoding="utf-8")
    await pc.mirror.run_once()
    assert (pc_dir / "Notes" / "plan.md").read_text(encoding="utf-8") == "# Plan\n- step one\n"
    (pc_dir / "Notes" / "plan.md").write_text("# Plan\n- step two\n", encoding="utf-8")
    await pc.mirror.run_once()
    assert (mac_dir / "Notes" / "plan.md").read_text(encoding="utf-8") == "# Plan\n- step two\n"

    # Deleting on one side deletes on the other, into Oracle's trash (nothing is lost).
    (pc_dir / "photo.bin").unlink()
    await pc.mirror.run_once()
    assert not (mac_dir / "photo.bin").exists()
    assert list((mac.paths.data_dir / "shared" / "trash").rglob("photo.bin"))
    (mac_dir / "Notes" / "plan.md").unlink()
    await pc.mirror.run_once()
    assert not (pc_dir / "Notes" / "plan.md").exists()
    assert list((pc.paths.data_dir / "shared" / "trash").rglob("plan.md"))


async def test_a_file_changed_on_both_sides_keeps_both_versions(linked) -> None:
    two, mac_dir, pc_dir = linked
    pc = two.pc
    (mac_dir / "list.txt").write_text("one\n", encoding="utf-8")
    await pc.mirror.run_once()
    (mac_dir / "list.txt").write_text("one\ntwo (Mac)\n", encoding="utf-8")
    (pc_dir / "list.txt").write_text("one\ntwo (PC)\n", encoding="utf-8")
    await pc.mirror.run_once()
    await pc.mirror.run_once()  # (the conflict copy goes to the home in the next round)
    assert (pc_dir / "list.txt").read_text(encoding="utf-8") == "one\ntwo (Mac)\n"
    copies = sorted(p.name for p in pc_dir.iterdir() if "conflict" in p.name)
    assert len(copies) == 1 and copies[0].startswith("list (conflict, ") and copies[0].endswith(".txt")
    assert (pc_dir / copies[0]).read_text(encoding="utf-8") == "one\ntwo (PC)\n"
    assert (mac_dir / copies[0]).read_text(encoding="utf-8") == "one\ntwo (PC)\n"
    assert pc.mirror.conflicts == 1

    # A file new on both sides with different content: the same.
    (mac_dir / "both.txt").write_bytes(b"mac")
    (pc_dir / "both.txt").write_bytes(b"pc")
    await pc.mirror.run_once()
    assert (pc_dir / "both.txt").read_bytes() == b"mac"
    assert pc.mirror.conflicts == 2


async def test_the_home_refuses_a_change_made_against_an_old_version(linked) -> None:
    two, mac_dir, _pc_dir = linked
    mac = two.mac
    (mac_dir / "a.txt").write_bytes(b"new")
    with pytest.raises(Exception) as e:
        await mac.shared_upload("a.txt", sha(b"old"), 3, sha(b"abc"))
    assert getattr(e.value, "status", 0) == 409 and getattr(e.value, "code", "") == "changed"
    with pytest.raises(Exception) as e:
        await mac.shared_delete("a.txt", sha(b"old"))
    assert getattr(e.value, "status", 0) == 409
    for bad in ("../x", "/etc/passwd", "a/../../b", "con.txt", "a\\b", ".hidden", "x:y"):
        with pytest.raises(Exception) as e:
            await mac.shared_upload(bad, "", 1, sha(b"x"))
        assert getattr(e.value, "status", 0) == 400, bad
    # A piece in the wrong place, or a file that arrives damaged, is refused.
    upload = await mac.shared_upload("b.txt", "", 3, sha(b"abc"))
    with pytest.raises(Exception) as e:
        await mac.shared_chunk(upload, 1, b"bc")
    assert getattr(e.value, "status", 0) == 409
    await mac.shared_chunk(upload, 0, b"abd")
    with pytest.raises(Exception) as e:
        await mac.shared_done(upload)
    assert getattr(e.value, "status", 0) == 422 and not (mac_dir / "b.txt").exists()


async def test_states_without_a_home_or_with_the_home_switched_off(linked) -> None:
    two, _mac_dir, _pc_dir = linked
    mac, pc = two.mac, two.pc
    await mac.update_settings({"sharedFolder": False})
    await pc.mirror.run_once()
    assert pc.mirror.state == "homeoff" and "Mac mini" in pc.mirror.text
    await pc.update_settings({"chatsHome": ""})
    await wait_for(lambda: pc.sync.link() is None)
    await pc.mirror.run_once()
    assert pc.mirror.state == "alone"
    await pc.update_settings({"sharedFolder": False})
    await pc.mirror.run_once()
    assert pc.mirror.state == "off"


async def test_the_shared_folder_over_http(linked) -> None:
    """The routes a paired device (here: the PC's Oracle through the Mac mini's gate) uses."""
    two, mac_dir, _pc_dir = linked
    pc = two.pc
    link = pc.sync.link()
    session = pc.sync.session()
    (mac_dir / "hello.txt").write_bytes(b"hello")
    async with session.get(f"{link.url}/api/shared/index", headers=link.headers()) as resp:
        assert resp.status == 200
        files = (await resp.json())["files"]
    assert files["hello.txt"]["sha"] == sha(b"hello") and files["hello.txt"]["size"] == 5
    async with session.get(f"{link.url}/api/shared/file", params={"path": "hello.txt"},
                           headers=link.headers()) as resp:
        assert resp.status == 200 and await resp.read() == b"hello"
    async with session.get(f"{link.url}/api/shared/file", params={"path": "../secret"},
                           headers=link.headers()) as resp:
        assert resp.status == 400
    async with session.get(f"{link.url}/api/shared/index") as resp:
        assert resp.status == 401  # (no paired device: nothing)
    async with session.post(f"{link.url}/api/shared/delete", json={"path": "hello.txt", "base": sha(b"nope")},
                            headers=link.headers()) as resp:
        assert resp.status == 409 and (await resp.json())["code"] == "changed"


def test_conflict_names_and_skipped_names() -> None:
    from datetime import datetime

    when = datetime(2026, 12, 21, 10, 15)
    assert shared_mod.conflict_name("Notes/plan.md", "Gaming PC", when) == \
        "Notes/plan (conflict, Gaming PC 2026-12-21 10.15).md"
    assert shared_mod.conflict_name("README", "PC", when) == "README (conflict, PC 2026-12-21 10.15)"
    assert shared_mod.conflict_name("a.tar.gz", "M:ac?", when) == "a.tar (conflict, Mac 2026-12-21 10.15).gz"
    for name in (".DS_Store", "~$report.docx", ".~lock.a.odt#", "x.tmp", "x.part", "x.crdownload", "Thumbs.db",
                 "desktop.ini", "backup~"):
        assert shared_mod.skipped(name), name
    for name in ("report.docx", "plan.md", "photo.JPG"):
        assert not shared_mod.skipped(name), name


def test_the_index_hashes_only_what_changed(tmp_path) -> None:  # noqa: F811
    folder = shared_mod.Folder(tmp_path / "s", tmp_path / "data")
    folder.ensure()
    (folder.root / "a.txt").write_bytes(b"one")
    calls = []
    real = shared_mod._file_sha

    def counting(path):
        calls.append(path)
        return real(path)

    shared_mod._file_sha = counting
    try:
        assert folder.index()["a.txt"]["sha"] == sha(b"one")
        assert folder.index()["a.txt"]["sha"] == sha(b"one")
        assert len(calls) == 1
        time.sleep(0.01)
        (folder.root / "a.txt").write_bytes(b"two")
        os.utime(folder.root / "a.txt", ns=(time.time_ns(), time.time_ns() + 10_000_000))
        assert folder.index()["a.txt"]["sha"] == sha(b"two")
        assert len(calls) == 2
    finally:
        shared_mod._file_sha = real


def locked(monkeypatch, *paths: Path) -> None:
    """These files can't be read, as while another program on Windows has them open for itself."""
    real = shared_mod._file_sha

    def read(path):
        if Path(path) in paths:
            raise PermissionError(13, "The process cannot access the file")
        return real(path)

    monkeypatch.setattr(shared_mod, "_file_sha", read)


@pytest.mark.parametrize("side", ["here", "home"])
async def test_a_file_that_cannot_be_read_right_now_is_not_a_deleted_one(linked, monkeypatch, side) -> None:
    two, mac_dir, pc_dir = linked
    pc = two.pc
    (mac_dir / "budget.xlsx").write_bytes(b"one")
    await pc.mirror.run_once()
    mine, other = (pc_dir, mac_dir) if side == "here" else (mac_dir, pc_dir)
    (mine / "budget.xlsx").write_bytes(b"one and two")  # (saved, and still open in the program)
    with monkeypatch.context() as m:
        locked(m, mine / "budget.xlsx")
        await pc.mirror.run_once()
        assert (other / "budget.xlsx").read_bytes() == b"one"
        assert (mine / "budget.xlsx").read_bytes() == b"one and two"
        assert pc.mirror.state == "ok" and "can't be read right now" in pc.mirror.text
    await pc.mirror.run_once()  # (closed: now the change goes over, and it is no conflict)
    assert (other / "budget.xlsx").read_bytes() == b"one and two"
    assert pc.mirror.conflicts == 0 and pc.mirror.text == "In step with Mac mini."


@pytest.mark.parametrize("side", ["here", "home"])
async def test_a_folder_that_cannot_be_listed_deletes_nothing(linked, monkeypatch, side) -> None:
    two, mac_dir, pc_dir = linked
    pc = two.pc
    (mac_dir / "Notes").mkdir()
    (mac_dir / "Notes" / "plan.md").write_bytes(b"plan")
    (mac_dir / "top.txt").write_bytes(b"top")
    await pc.mirror.run_once()
    mine, other = (pc_dir, mac_dir) if side == "here" else (mac_dir, pc_dir)
    real = os.scandir
    for shut in (mine / "Notes", mine):
        with monkeypatch.context() as m:
            def scandir(path, shut=shut):
                if Path(path) == shut:
                    raise PermissionError(1, "Operation not permitted")
                return real(path)

            m.setattr(shared_mod.os, "scandir", scandir)
            await pc.mirror.run_once()
        assert (other / "Notes" / "plan.md").exists() and (other / "top.txt").exists(), shut
    (mine / "Notes" / "plan.md").unlink()  # (a real deletion still goes over)
    await pc.mirror.run_once()
    assert not (other / "Notes" / "plan.md").exists() and (other / "top.txt").exists()


@pytest.mark.parametrize("side", ["here", "home"])
async def test_files_beyond_the_limits_are_not_deleted_on_the_other_side(linked, monkeypatch, side) -> None:
    two, mac_dir, pc_dir = linked
    pc = two.pc
    for name in ("a.txt", "b.txt", "z.txt"):
        (mac_dir / name).write_bytes(name.encode())
    await pc.mirror.run_once()
    mine, other = (pc_dir, mac_dir) if side == "here" else (mac_dir, pc_dir)
    with monkeypatch.context() as m:
        m.setattr(shared_mod, "MAX_FILES", 2)
        await pc.mirror.run_once()
    assert (other / "z.txt").exists() and (mine / "z.txt").exists()
    with monkeypatch.context() as m:
        m.setattr(shared_mod, "MAX_FILE_BYTES", 8)
        (mine / "a.txt").write_bytes(b"grown over the limit")
        await pc.mirror.run_once()
    assert (other / "a.txt").read_bytes() == b"a.txt"


@pytest.mark.parametrize("side", ["here", "home"])
async def test_another_place_for_the_folder_deletes_nothing(linked, tmp_path, side) -> None:  # noqa: F811
    two, mac_dir, pc_dir = linked
    mac, pc = two.mac, two.pc
    (mac_dir / "keep.txt").write_bytes(b"keep")
    await pc.mirror.run_once()
    new = tmp_path / side / "Elsewhere"
    new.parent.mkdir()
    await (pc if side == "here" else mac).update_settings({"sharedFolderPath": str(new)})
    await pc.mirror.run_once()
    assert (new / "keep.txt").read_bytes() == b"keep"
    assert (mac_dir / "keep.txt").exists() and (pc_dir / "keep.txt").exists()
    # From here on it is compared as before: a deletion goes over again.
    (new / "keep.txt").unlink()
    await pc.mirror.run_once()
    assert not ((mac_dir if side == "here" else pc_dir) / "keep.txt").exists()


async def test_a_whole_folder_that_is_gone_here_comes_back(linked) -> None:
    two, mac_dir, pc_dir = linked
    pc = two.pc
    (mac_dir / "keep.txt").write_bytes(b"keep")
    await pc.mirror.run_once()
    shutil.rmtree(pc_dir)
    await pc.mirror.run_once()
    assert (mac_dir / "keep.txt").exists() and (pc_dir / "keep.txt").read_bytes() == b"keep"


def as_before_3_12(pc) -> None:
    """The PC's notes as an older Oracle left them: without the folders' ids."""
    path = pc.paths.data_dir / "shared" / "state.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({"version": 1, "home": raw["home"], "base": raw["base"]}), encoding="utf-8")


@pytest.mark.parametrize("what", ["one file", "all of it", "another place"])
async def test_the_first_round_after_an_update_deletes_nothing(linked, tmp_path, what) -> None:  # noqa: F811
    two, mac_dir, pc_dir = linked
    pc = two.pc
    await fill(two, mac_dir, pc_dir)
    await pc.mirror.close()
    as_before_3_12(pc)
    if what == "one file":
        (pc_dir / "a.txt").unlink()
    elif what == "all of it":
        shutil.rmtree(pc_dir)
    else:
        pc_dir = tmp_path / "pc" / "New"
        await pc.update_settings({"sharedFolderPath": str(pc_dir)})
    await pc.mirror.run_once()
    assert held(mac_dir) == held(pc_dir) == FILES
    (pc_dir / "a.txt").unlink()  # (from here on a deletion goes over again)
    await pc.mirror.run_once()
    assert not (mac_dir / "a.txt").exists()


FILES = {"a.txt": b"a", "b.txt": b"b", "Sub/c.txt": b"c" * 5000}


async def fill(two, mac_dir: Path, pc_dir: Path) -> None:
    for rel, data in FILES.items():
        (mac_dir / rel).parent.mkdir(exist_ok=True)
        (mac_dir / rel).write_bytes(data)
    await two.pc.mirror.run_once()
    assert held(pc_dir) == FILES


def held(folder: Path) -> dict[str, bytes]:
    """The shared files in a folder (Oracle's own start with a dot)."""
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*")
            if p.is_file() and not p.relative_to(folder).parts[0].startswith(".")}


@pytest.mark.parametrize("side", ["here", "home"])
@pytest.mark.parametrize("moment", ["before", "during"])
async def test_a_folder_that_goes_while_it_is_read_deletes_nothing(linked, monkeypatch, side, moment) -> None:
    two, mac_dir, pc_dir = linked  # (a drive that is pulled out)
    pc = two.pc
    await fill(two, mac_dir, pc_dir)
    await pc.mirror.close()
    root, other = (pc_dir, mac_dir) if side == "here" else (mac_dir, pc_dir)
    left = [0 if moment == "before" else 1]
    real = os.scandir

    def scandir(path):
        if str(path).startswith(str(root)):
            if left[0] == 0 and root.exists():
                os.rename(root, root.with_name("away"))
            left[0] -= 1
        return real(path)

    monkeypatch.setattr(shared_mod.os, "scandir", scandir)
    await pc.mirror.run_once()
    monkeypatch.undo()
    assert not root.exists() and held(other) == FILES
    assert pc.mirror.view()["state"] == "problem"


@pytest.mark.parametrize("side", ["here", "home"])
async def test_a_folder_made_again_by_a_copy_is_another_one(linked, monkeypatch, side) -> None:
    two, mac_dir, pc_dir = linked
    pc = two.pc
    await fill(two, mac_dir, pc_dir)
    await pc.mirror.close()
    root, other = (pc_dir, mac_dir) if side == "here" else (mac_dir, pc_dir)
    (other / "new.txt").write_bytes(b"new")
    real, gone = shared_mod.Mirror._settle, []

    async def settle(self, *args):
        if not gone:
            gone.append(True)
            shutil.rmtree(root)
        return await real(self, *args)

    monkeypatch.setattr(shared_mod.Mirror, "_settle", settle)
    for _ in range(3):
        pc.mirror._held.clear()
        await pc.mirror.run_once()
    assert gone and held(other) == {**FILES, "new.txt": b"new"}


async def test_an_id_that_could_not_be_written_is_not_the_old_one(linked, monkeypatch) -> None:
    two, mac_dir, pc_dir = linked
    pc = two.pc
    await fill(two, mac_dir, pc_dir)
    await pc.mirror.close()
    shutil.rmtree(pc_dir)
    real, failed = shared_mod.write_json_atomic, []

    def write(*args, **kwargs):
        if not failed:
            failed.append(True)
            raise OSError("the disk is full")
        return real(*args, **kwargs)

    monkeypatch.setattr(shared_mod, "write_json_atomic", write)
    await pc.mirror.run_once()
    await pc.mirror.run_once()
    assert failed and held(mac_dir) == held(pc_dir) == FILES


async def test_a_copy_that_is_not_complete_yet_deletes_nothing(linked, tmp_path) -> None:  # noqa: F811
    two, mac_dir, pc_dir = linked
    pc = two.pc
    await fill(two, mac_dir, pc_dir)
    new = tmp_path / "pc" / "Copy"
    shutil.copytree(pc_dir, new)  # (with the file that holds the id)
    (new / "b.txt").unlink()
    await pc.update_settings({"sharedFolderPath": str(new)})
    await pc.mirror.run_once()
    assert held(mac_dir) == held(new) == FILES


@pytest.mark.skipif(os.name == "nt", reason="Windows lets only some people make links")
@pytest.mark.parametrize("rel", ["a.txt", "Sub"])
async def test_what_became_a_link_is_not_deleted(linked, tmp_path, rel) -> None:  # noqa: F811
    two, mac_dir, pc_dir = linked
    pc = two.pc
    await fill(two, mac_dir, pc_dir)
    os.rename(pc_dir / rel, tmp_path / "elsewhere")
    os.symlink(tmp_path / "elsewhere", pc_dir / rel)
    await pc.mirror.run_once()
    view = pc.mirror.view()
    assert held(mac_dir) == FILES
    assert view["state"] == "ok" and "can't be read" not in view["text"]  # (a link is no trouble)


def test_a_copy_for_the_trash_that_fails_leaves_no_half_file(tmp_path, monkeypatch) -> None:  # noqa: F811
    (tmp_path / "root").mkdir()
    folder = shared_mod.Folder(tmp_path / "root", tmp_path / "data")
    (folder.root / "a.txt").write_bytes(b"old" * 100)
    temp = folder._temp()
    temp.write_bytes(b"new")

    def half(_src, dest, **_kwargs):
        Path(dest).write_bytes(b"old")
        raise OSError("the disk is full")

    monkeypatch.setattr(shared_mod.shutil, "copy2", half)
    with pytest.raises(OSError):
        folder.place("a.txt", temp, sha(b"new"), base=sha(b"old" * 100))
    assert (folder.root / "a.txt").read_bytes() == b"old" * 100
    assert not [p for p in (tmp_path / "data").rglob("*") if p.is_file()]


async def test_the_home_without_its_folder_is_not_called_an_old_oracle(linked) -> None:
    two, mac_dir, pc_dir = linked
    pc = two.pc
    (mac_dir / "keep.txt").write_bytes(b"keep")
    await pc.mirror.run_once()
    shutil.rmtree(mac_dir)
    await pc.mirror.run_once()
    assert pc.mirror.state == "problem" and "isn't there" in pc.mirror.text and "Mac mini" in pc.mirror.text
    assert (pc_dir / "keep.txt").exists()


async def test_a_file_that_is_open_here_leaves_no_copies_behind(linked, monkeypatch) -> None:
    """Windows doesn't let a file be replaced while a program has it open."""
    two, mac_dir, pc_dir = linked
    pc = two.pc
    (mac_dir / "talk.pptx").write_bytes(b"one")
    await pc.mirror.run_once()
    (mac_dir / "talk.pptx").write_bytes(b"one and two")
    real, fetched = os.replace, []

    def replace(src, dst):
        if Path(dst) == pc_dir / "talk.pptx":
            fetched.append(src)
            raise PermissionError(13, "The process cannot access the file")
        return real(src, dst)

    with monkeypatch.context() as m:
        m.setattr(shared_mod.os, "replace", replace)
        for _ in range(3):
            await pc.mirror.run_once()
    assert len(fetched) == 1  # (not fetched again every ten seconds)
    assert (pc_dir / "talk.pptx").read_bytes() == b"one"
    assert not list((pc_dir / ".oracle-uploads").iterdir())
    assert not [p for p in (pc.paths.data_dir / "shared" / "trash").rglob("*") if p.is_file()]
    pc.mirror._held.clear()  # (a minute later, closed)
    await pc.mirror.run_once()
    assert (pc_dir / "talk.pptx").read_bytes() == b"one and two"


def test_a_deleted_file_that_is_still_open_leaves_no_copy_in_the_trash(tmp_path, monkeypatch) -> None:  # noqa: F811
    folder = shared_mod.Folder(tmp_path / "s", tmp_path / "data")
    folder.ensure()
    (folder.root / "Notes").mkdir()
    (folder.root / "Notes" / "a.txt").write_bytes(b"one")

    def move(src, dst):  # (what shutil.move does then on Windows: it copies, and can't remove the file)
        shutil.copy2(src, dst)
        raise PermissionError(13, "The process cannot access the file")

    with monkeypatch.context() as m:
        m.setattr(shared_mod.shutil, "move", move)
        with pytest.raises(PermissionError):
            folder.to_trash("Notes/a.txt")
    assert (folder.root / "Notes" / "a.txt").read_bytes() == b"one"
    assert not list((tmp_path / "data" / "trash").iterdir())
    folder.to_trash("Notes/a.txt")
    assert [p.read_bytes() for p in (tmp_path / "data" / "trash").rglob("a.txt")] == [b"one"]


async def test_a_round_asked_for_during_a_round_is_not_forgotten(monkeypatch, tmp_path) -> None:  # noqa: F811
    mirror = shared_mod.Mirror(folder=lambda: None, link=lambda: None, session=lambda: None,
                               state_path=tmp_path / "state.json", machine=lambda: "PC")
    monkeypatch.setattr(shared_mod, "SYNC_SECONDS", 60.0)
    rounds = []

    async def one_round() -> None:
        rounds.append(1)
        if len(rounds) == 1:
            mirror.poke()  # ("Copy now", or more left to copy)

    monkeypatch.setattr(mirror, "run_once", one_round)
    mirror.start()
    try:
        await wait_for(lambda: len(rounds) == 2)
    finally:
        await mirror.close()
