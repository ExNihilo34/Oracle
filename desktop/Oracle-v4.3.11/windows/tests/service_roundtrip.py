"""Opt-in contract test from the repository root after the Windows Release tests.

The mock engine requests one fixed calculation. Only the temporary test app can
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


@pytest.mark.parametrize("choice", ["allow", "deny"])
async def test_windows_reviews_the_current_program(make_app, tmp_path, choice):
    assert CLIENT.is_file(), "Run the Windows tests in Release first."
    app, _, watch = await fixture._ready(make_app, tmp_path, codeRun=True)
    try:
        chat = await app.create_chat()
        cid = chat["id"]
        await app.send_message(cid, 'mock:tool run_python {"code": "print(17 * 23)"}')
        for _ in range(500):
            first = await app.get_chat(cid)
            steps = first["messages"][-1].get("steps") or []
            if steps and steps[-1]["status"] == "waiting":
                break
            await asyncio.sleep(0.02)
        else:
            pytest.fail("No approval reached the isolated chat.")
        (step,) = steps
        assert step["code"] == "print(17 * 23)" and step["askOnce"]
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
        assert decision == choice and decision in ("allow", "deny")
        await app.answer_step(cid, step["id"], decision, step["askId"])
        final = await fixture.reply_of(app, cid)
        assert final["type"] == "done"
        (result,) = final["message"]["steps"]
        if choice == "allow":
            assert result["status"] == "done" and result["output"] == "391"
        else:
            assert result["status"] == "refused" and not result.get("output")
    finally:
        await watch.__aexit__(None, None, None)
