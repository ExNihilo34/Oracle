"""Oracle 3.5: the shared folder, with two real Oracles in this process (the Mac mini, the home,
and the PC, which shows the Mac mini's chats), each with its gateway; the PC's mirror reaches the
Mac mini's gateway through the Mac mini's gate, as in tests/test_sync_app.py."""

from __future__ import annotations

import hashlib
import os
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
