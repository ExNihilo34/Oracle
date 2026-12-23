"""Offline Delphi settings fixtures. Run python -I -B tests/test_delphi_host.py."""

import importlib.util
import json
from email.message import Message
from pathlib import Path
import unittest
from unittest.mock import Mock, patch


spec = importlib.util.spec_from_file_location("helper", Path(__file__).resolve().parents[1] / "DelphiHost.py")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class DelphiTests(unittest.TestCase):
    def setUp(self):
        block = patch.object(helper.http.client, "HTTPConnection", side_effect=AssertionError("No real network"))
        self.addCleanup(block.stop)
        block.start()
        command = patch.object(helper.subprocess, "run", side_effect=AssertionError("No real process"))
        self.addCleanup(command.stop)
        command.start()
        self.settings = dict(keepAwake=False, startAtLogin=False, openChatOnStartup=True, revision=17, untouched="sample")
        self.auth = dict(authenticated=True, local=True, pairingRequired=False)
        self.ping = {"app": "oracle"}
        self.writes = []

    def api(self, path, changes=None):
        if path == "/api/ping":
            return self.ping
        if path == "/api/auth":
            return self.auth
        self.assertEqual(path, "/api/settings")
        if changes is not None:
            self.writes.append(changes)
            self.settings.update(changes)
        return dict(self.settings)

    def run_helper(self, verb):
        with patch.object(helper, "api", self.api), patch.object(helper, "check_mac"):
            return helper.run(verb)

    def test_mac_name_and_platform(self):
        with patch.object(helper.sys, "platform", "win32"):
            self.assertRaises(helper.Unavailable, helper.check_mac)
        with patch.object(helper.sys, "platform", "darwin"), patch.object(helper.subprocess, "run") as tool:
            tool.return_value.stdout = b"Elsewhere\n"
            self.assertRaises(helper.Unavailable, helper.check_mac)
            tool.return_value.stdout = b"Delphi\n"
            helper.check_mac()
            self.assertEqual(tool.call_args.args[0], ["/usr/sbin/scutil", "--get", "ComputerName"])
        self.assertRaises(helper.Unavailable, helper.run, "other")

    def test_status_only_reports_flags(self):
        self.assertEqual(self.run_helper("status"), dict(keepAwake=False, startAtLogin=False, openChatOnStartup=True))
        self.assertEqual(self.writes, [])

    def test_modes_are_minimal_and_idempotent(self):
        for mode, opens in (("server", False), ("interactive", True)):
            expected = dict(keepAwake=True, startAtLogin=True, openChatOnStartup=opens)
            self.assertEqual(self.run_helper(mode), expected)
            self.assertEqual(self.writes[-1], {**expected, "revision": 17})
            self.assertEqual(self.run_helper(mode), expected)
        self.assertEqual(len(self.writes), 2)
        self.assertEqual(self.settings["untouched"], "sample")

    def test_invalid_state_blocks_updates(self):
        for obj, key, value in ((self.ping, "app", "unrelated"), (self.auth, "local", False),
                                (self.auth, "pairingRequired", True), (self.auth, "authenticated", False),
                                (self.settings, "revision", True), (self.settings, "keepAwake", "true")):
            with self.subTest(field=key), patch.dict(obj, {key: value}):
                self.assertRaises(helper.Unavailable, self.run_helper, "server")
        self.assertEqual(self.writes, [])

    def test_readback_required(self):
        def uncommitted(path, changes=None):
            return changes if changes is not None else self.api(path)
        with patch.object(helper, "api", uncommitted), patch.object(helper, "check_mac"):
            self.assertRaises(helper.Unavailable, helper.run, "server")

    def test_http_boundary(self):
        with patch.object(helper.http.client, "HTTPConnection") as connection:
            response = Mock(status=200)
            response.headers = Message()
            response.headers["Content-Type"] = "application/json"
            response.read.return_value = b"{}"
            connection.return_value.getresponse.return_value = response
            self.assertRaises(helper.Unavailable, helper.api, "/api/models")
            connection.assert_not_called()
            self.assertRaises(helper.Unavailable, helper.api, "/api/settings", {"other": True})
            changes = dict(keepAwake=True, startAtLogin=True, openChatOnStartup=False, revision=3)
            helper.api("/api/settings", changes)
            connection.assert_called_with("127.0.0.1", 8484, timeout=3)
            sent = connection.return_value.request.call_args
            self.assertEqual(sent.args, ("PUT", "/api/settings"))
            self.assertEqual(json.loads(sent.kwargs["body"]), changes)
            self.assertEqual(sent.kwargs["headers"]["Origin"], "http://127.0.0.1:8484")
            self.assertEqual(sent.kwargs["headers"]["Content-Type"], "application/json")
            for status, body in ((302, b"{}"), (423, b"{}"), (200, b"[]"), (200, b'{"a":1,"a":2}'),
                                 (200, b" " * (helper.LIMIT + 1))):
                response.status = status
                response.read.return_value = body
                self.assertRaises(helper.Unavailable, helper.api, "/api/settings")


if __name__ == "__main__":
    unittest.main()
