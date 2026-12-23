"""Opt-in contract test from the repository root after the Windows Release tests.

The mock engine requests a fixed calculation or sample edit. Only the temporary test app can
receive its answer. No endpoint, machine, stored conversation or credential is used.
"""

import asyncio
import json
from pathlib import Path

import pytest

from tests import test_own_app as fixture

make_app = fixture.make_app
pytestmark = pytest.mark.oracle26
CLIENT = Path(__file__).parent / "bin" / "Release" / "net10.0" / "CoreTests.dll"


@pytest.mark.parametrize(("choice", "path"), [
    ("allow", None), ("deny", None), ("allow-all", "Notes/sample.txt"),
    ("allow-all", "sample.txt"), ("allow-all", r"Notes\sample.txt"),
])
async def test_windows_reviews_the_current_step(make_app, tmp_path, choice, path):
    assert CLIENT.is_file(), "Run the Windows tests in Release first."
    app, _, watch = await fixture._ready(make_app, tmp_path, codeRun=True)
    try:
        if path is None:
            chat = await app.create_chat()
            prompt = 'mock:tool run_python {"code": "print(17 * 23)"}'
        else:
            notes = tmp_path / "notes"
            notes.mkdir()
            sample = notes / "sample.txt"
            sample.write_text("winter", encoding="utf-8")
            folder = await app.add_work_folder(str(notes), access="edit", name="Notes")
            chat = await app.create_chat(folders=[folder["id"]])
            assert app.status()["sync"]["state"] == "off"
            prompt = "mock:tool edit_file " + json.dumps({"path": path, "old_text": "winter", "new_text": "spring"})
        cid = chat["id"]
        await app.send_message(cid, prompt)
        for _ in range(500):
            first = await app.get_chat(cid)
            steps = first["messages"][-1].get("steps") or []
            if steps and steps[-1]["status"] == "waiting":
                break
            await asyncio.sleep(0.02)
        else:
            pytest.fail("No approval reached the isolated chat.")
        (step,) = steps
        if path is None:
            assert step["code"] == "print(17 * 23)" and step["askOnce"]
        else:
            assert step["ask"] == "Change Notes/sample.txt?" and sample.read_text(encoding="utf-8") == "winter"
        snapshots = json.dumps(first) + "\n"
        await asyncio.sleep(0.15)
        snapshots += json.dumps(await app.get_chat(cid)) + "\n"
        client = await asyncio.create_subprocess_exec(
            "dotnet", str(CLIENT), "--service-roundtrip", choice,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            answer, _ = await asyncio.wait_for(client.communicate(snapshots.encode("ascii")), 20)
        finally:
            if client.returncode is None:
                client.kill()
                await client.wait()
        assert client.returncode == 0, "The Windows review rejected the temporary service request."
        decision = answer.decode("ascii").strip()
        assert decision == choice and decision in ("allow", "deny", "allow-all")
        await app.answer_step(cid, step["id"], decision, step["askId"])
        final = await fixture.reply_of(app, cid)
        assert final["type"] == "done"
        (result,) = final["message"]["steps"]
        if choice == "allow-all":
            assert result["status"] == "done" and sample.read_text(encoding="utf-8") == "spring"
        elif choice == "allow":
            assert result["status"] == "done" and result["output"] == "391"
        else:
            assert result["status"] == "refused" and not result.get("output")
    finally:
        await watch.__aexit__(None, None, None)
