"""Delphi's installed, one-shot Oracle settings helper. No shell or network listener."""

import http.client
import json
import signal
import subprocess
import sys


FIELDS = ("keepAwake", "startAtLogin", "openChatOnStartup")
MODES = {"server": (True, True, False), "interactive": (True, True, True)}
ROUTES = ("/api/ping", "/api/auth", "/api/settings")
LIMIT = 2 * 1024 * 1024


class Unavailable(Exception):
    """Exit without exposing local settings or the backend's error body."""


def checked_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Unavailable()
    return obj


def check_mac():
    if sys.platform != "darwin":
        raise Unavailable()
    result = subprocess.run(
        ["/usr/sbin/scutil", "--get", "ComputerName"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        check=True, timeout=2,
    )
    if result.stdout.rstrip(b"\r\n") != b"Delphi":
        raise Unavailable()


def api(path, changes=None):
    if path not in ROUTES or (changes is not None and path != "/api/settings"):
        raise Unavailable()
    # HTTPConnection uses a direct socket. Never follow a redirect or consult
    # proxy configuration, even when the user's shell supplies it.
    client = http.client.HTTPConnection("127.0.0.1", 8484, timeout=3)
    try:
        headers = {"Origin": "http://127.0.0.1:8484", "Accept": "application/json"}
        data = None
        if changes is not None:
            if (set(changes) != set(FIELDS) | {"revision"}
                    or type(changes["revision"]) is not int
                    or any(type(changes[key]) is not bool for key in FIELDS)
                    or tuple(changes[key] for key in FIELDS) not in MODES.values()):
                raise Unavailable()
            headers["Content-Type"] = "application/json"
            data = json.dumps(changes).encode("utf-8")
        client.request("GET" if data is None else "PUT", path, body=data, headers=headers)
        response = client.getresponse()
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise Unavailable()
        raw = response.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise Unavailable()
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=checked_object)
        if not isinstance(result, dict):
            raise Unavailable()
        return result
    finally:
        client.close()


def flags(settings):
    if any(type(settings.get(key)) is not bool for key in FIELDS):
        raise Unavailable()
    return {key: settings[key] for key in FIELDS}


def run(verb):
    if verb != "status" and verb not in MODES:
        raise Unavailable()
    check_mac()
    identity = api("/api/ping")
    if identity.get("app") != "oracle":
        raise Unavailable()
    auth = api("/api/auth")
    if auth.get("authenticated") is not True or auth.get("local") is not True or auth.get("pairingRequired") is not False:
        raise Unavailable()
    settings = api("/api/settings")
    current = flags(settings)
    if verb == "status":
        return current
    wanted = dict(zip(FIELDS, MODES[verb]))
    if current != wanted:
        revision = settings.get("revision")
        if type(revision) is not int or revision < 0:
            raise Unavailable()
        saved = api("/api/settings", {**wanted, "revision": revision})
        if flags(saved) != wanted or flags(api("/api/settings")) != wanted:
            raise Unavailable()
    return wanted


if __name__ == "__main__":
    try:
        if sys.platform == "darwin":
            signal.alarm(15)
        if len(sys.argv) != 2:
            raise Unavailable()
        print(json.dumps(run(sys.argv[1]), separators=(",", ":")))
    except Exception:
        # Deliberately never print response data, addresses, exceptions or a traceback.
        sys.exit(1)
