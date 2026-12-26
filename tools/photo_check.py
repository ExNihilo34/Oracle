"""Does a built Oracle read an iPhone photo (HEIC)? CI runs this with Oracle.exe and Oracle.app.

    python tools/photo_check.py dist/Oracle/Oracle.exe

It starts the program as Oracle starts itself for such a photo (``--extract``, see
``oracle.extract``) and looks at the colours of the JPEG that comes back."""

from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

PHOTO = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "photos" / "iphone.heic"


def main() -> int:
    with tempfile.TemporaryDirectory() as folder:
        result = Path(folder) / "result.json"
        subprocess.run([*sys.argv[1:], "--extract", str(PHOTO), "photo", str(result)], check=True, timeout=120)
        found = json.loads(result.read_text(encoding="utf-8"))
    if found["status"] != "ready":
        print("The photo wasn't read:", found["note"])
        return 1
    picture = Image.open(io.BytesIO(base64.b64decode(found["text"].split(",", 1)[1]))).convert("RGB")
    colours = {name for _, (r, g, b) in picture.resize((60, 40)).getcolors(2400)
               for name, hit in (("red", r > 200 and b < 60), ("blue", b > 200 and r < 60)) if hit}
    print("Read:", picture.size, sorted(colours))
    return 0 if colours == {"red", "blue"} else 1


if __name__ == "__main__":
    sys.exit(main())
