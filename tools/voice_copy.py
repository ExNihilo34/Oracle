"""Fetch the speaking voice's archive for Oracle's own copy of it (CI's release job).

    python tools/voice_copy.py --tag          print the name of the release that holds the copy
    python tools/voice_copy.py --out FOLDER   download the archive, check it, write NOTICE.md beside it

The archive's name and checksum are read from oracle/speech.py (KOKORO) without importing Oracle,
so this runs with Python alone. An archive with another checksum is never kept.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import sys
import urllib.request
from pathlib import Path

SPEECH = Path(__file__).resolve().parent.parent / "oracle" / "speech.py"

NOTICE = """These are the files of Oracle's speaking voice, not a version of Oracle. Oracle downloads them by itself
when the original can't be used. Please leave this release in place.

`{name}.tar.bz2` is an unchanged copy of the archive published by
[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models).
SHA-256: `{sha256}`

What is in it, and its licences:

* **Kokoro-82M**, the voice model and its voices, by hexgrad: Apache License 2.0 (the file `LICENSE` in the
  archive). https://huggingface.co/hexgrad/Kokoro-82M
* **espeak-ng-data**, pronunciation data from eSpeak NG: GNU General Public License, version 3 (`GPL-3.0.txt`
  here). Source: https://github.com/espeak-ng/espeak-ng and the copy sherpa-onnx builds from,
  https://github.com/csukuangfj/espeak-ng
* **dict**, Chinese word lists from cppjieba: MIT License. https://github.com/yanyiwu/cppjieba
"""


def constants(source: str) -> tuple[str, str, str]:
    """(archive name, checksum, download folder) as oracle/speech.py states them."""
    values = {t.id: node.value for node in ast.parse(source).body if isinstance(node, ast.Assign)
              for t in node.targets if isinstance(t, ast.Name)}
    kokoro = values["KOKORO"]
    assert isinstance(kokoro, ast.Call)
    name, _kind, _mb, sha256 = (ast.literal_eval(a) for a in kokoro.args)
    return name, sha256, ast.literal_eval(values["RELEASES"])


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Fetch the speaking voice's archive for Oracle's own copy.")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--tag", action="store_true", help="print the release's name")
    what.add_argument("--out", type=Path, help="folder for the archive and NOTICE.md")
    args = parser.parse_args(argv)
    name, sha256, releases = constants(SPEECH.read_text(encoding="utf-8"))
    if args.tag:
        print(f"voice-files-{sha256[:8]}")
        return 0
    args.out.mkdir(parents=True, exist_ok=True)
    archive = args.out / f"{name}.tar.bz2"
    digest = hashlib.sha256()
    with urllib.request.urlopen(f"{releases}/{archive.name}", timeout=60) as src, open(archive, "wb") as dst:
        while block := src.read(1024 * 1024):
            digest.update(block)
            dst.write(block)
    if digest.hexdigest() != sha256:
        archive.unlink()
        print(f"The archive's checksum is {digest.hexdigest()}, not {sha256}: no copy was made.", file=sys.stderr)
        return 1
    (args.out / "NOTICE.md").write_text(NOTICE.format(name=name, sha256=sha256), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
