"""PyInstaller entry point for Oracle.exe (same as ``python -m oracle``).

One extra mode, run by the uninstaller (installer.iss, [UninstallRun]):

    Oracle.exe --cleanup-remote

removes the Tailscale Serve share that Oracle's remote access set up
(``tailscale serve --bg`` outlives Oracle, so after an uninstall nothing else
would ever switch it off). Exactly as when the user turns remote access off in
Oracle, the share is removed only when it points at Oracle's own port
(``http://127.0.0.1:<port from config.json>``); anything else shared through
Tailscale is left alone. It never starts Oracle itself and always exits quickly.
"""

from __future__ import annotations

import sys
from typing import Any, Optional

CLEANUP_REMOTE = "--cleanup-remote"


async def _cleanup_remote(ts: Any, paths: Any) -> int:
    from oracle import remote
    from oracle.config import normalize, read_json

    data = read_json(paths.config, {})
    port = normalize(data if isinstance(data, dict) else {})["port"]
    manager = remote.RemoteManager(ts if ts is not None else remote.Tailscale(), port,
                                   state_path=paths.data_dir / "remote.json")
    try:
        status = await manager.apply("off")  # removes the share only if it points at Oracle
    finally:
        await manager.close()
    return 0 if status.get("state") == "off" else 1


def cleanup_remote(ts: Any = None, paths: Any = None) -> int:
    """Remove Oracle's Tailscale Serve share, if there is one. 0 = nothing of Oracle's is
    shared any more (or Tailscale isn't installed); 1 = it couldn't be checked or removed.
    Never raises: the uninstaller must go on either way."""
    import asyncio

    try:
        from oracle.config import Paths

        return asyncio.run(_cleanup_remote(ts, paths if paths is not None else Paths.default()))
    except Exception:  # noqa: BLE001
        return 1


def run(argv: Optional[list[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if CLEANUP_REMOTE in args:
        return cleanup_remote()
    from oracle.main import main

    return main(argv)


if __name__ == "__main__":
    raise SystemExit(run())
