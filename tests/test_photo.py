"""Photos for a message that browsers can't show (HEIC, TIFF): oracle.extract.photo_in_child."""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

import pytest
from PIL import Image

from oracle import extract
from oracle.schema import UserError

PHOTOS = Path(__file__).parent / "fixtures" / "photos"


def _picture(url: str) -> Image.Image:
    head, data = url.split(",", 1)
    assert head == "data:image/jpeg;base64"
    picture = Image.open(io.BytesIO(base64.b64decode(data)))
    assert picture.format == "JPEG"
    return picture


def _bytes(picture: Image.Image, kind: str = "TIFF", **options) -> bytes:
    out = io.BytesIO()
    picture.save(out, kind, **options)
    return out.getvalue()


async def test_an_iphone_photo_becomes_a_jpeg():
    if sys.version_info >= (3, 15):
        pytest.importorskip("pi_heif")  # (no build for this Python yet; CI and the programs use 3.12)
    picture = _picture(await extract.photo_in_child((PHOTOS / "iphone.heic").read_bytes())).convert("RGB")
    small = picture.resize((60, 40))
    assert any(r > 200 and b < 60 for _, (r, g, b) in small.getcolors(2400))
    assert any(b > 200 and r < 60 for _, (r, g, b) in small.getcolors(2400))


async def test_a_large_picture_is_made_smaller_in_a_program_of_its_own():
    picture = _picture(await extract.photo_in_child(_bytes(Image.new("RGB", (3200, 1600), "red"))))
    assert picture.size == (1600, 800)


def test_a_photo_stands_upright_and_see_through_parts_are_white(tmp_path, monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", Image.MAX_IMAGE_PIXELS)  # (put back: this runs in the tests' own process)
    exif = Image.Exif()
    exif[0x0112] = 6  # taken upright: the camera stores it lying on its side
    source = tmp_path / "photo"
    source.write_bytes(_bytes(Image.new("RGB", (200, 100), "blue"), exif=exif))
    assert _picture(extract.extract_file(source, extract.PHOTO).text).size == (100, 200)
    source.write_bytes(_bytes(Image.new("RGBA", (20, 20), (255, 0, 0, 0))))
    assert min(_picture(extract.extract_file(source, extract.PHOTO).text).getpixel((5, 5))) > 250


async def test_what_is_no_picture_gets_a_plain_sentence():
    with pytest.raises(UserError, match="couldn't read this picture"):
        await extract.photo_in_child(b"not a photo")


def test_a_picture_with_too_many_pixels_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", Image.MAX_IMAGE_PIXELS)
    monkeypatch.setattr(extract, "PHOTO_PIXELS", 1000)
    source = tmp_path / "photo"
    source.write_bytes(_bytes(Image.new("RGB", (100, 100), "red")))
    found = extract.extract_file(source, extract.PHOTO)
    assert (found.status, found.note) == ("failed", extract.MSG_PHOTO_HUGE)


def test_no_other_program_reads_a_file_that_only_calls_itself_a_photo(tmp_path, monkeypatch):
    """Pillow hands EPS to Ghostscript when that is installed; the name .heic must not lead there."""
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", Image.MAX_IMAGE_PIXELS)
    source = tmp_path / "photo"
    source.write_bytes(_bytes(Image.new("RGB", (20, 20), "red"), "EPS"))
    from PIL import EpsImagePlugin
    monkeypatch.setattr(EpsImagePlugin, "Ghostscript", lambda *a, **k: pytest.fail("Ghostscript was started"))
    found = extract.extract_file(source, extract.PHOTO)
    assert (found.status, found.note) == ("failed", extract.MSG_PHOTO)


def test_a_photo_is_still_no_project_file():
    assert extract.PHOTO not in extract.KINDS
    assert extract.kind_of("IMG_1.HEIC", (PHOTOS / "iphone.heic").read_bytes()) == "picture"
