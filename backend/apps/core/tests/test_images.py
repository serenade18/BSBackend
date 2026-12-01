import io

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.core import images

from .images import image_bytes, upload


@pytest.mark.parametrize(("fmt", "ext"), [("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "webp")])
def test_png_jpg_and_webp_are_accepted_and_reencoded(fmt, ext):
    clean = images.reencode(upload(f"Logo File.{ext}", fmt))
    assert clean.name == f"Logo File.{ext}"
    with Image.open(io.BytesIO(clean.read())) as img:
        assert img.format == fmt
        assert img.size == (40, 30)


def test_the_extension_follows_the_real_format_not_the_name():
    clean = images.reencode(SimpleUploadedFile("photo.webp", image_bytes("PNG")))
    assert clean.name == "photo.png"


@pytest.mark.parametrize(
    "file",
    [
        SimpleUploadedFile("anim.gif", image_bytes("GIF", mode="RGB")),
        SimpleUploadedFile("notes.png", b"definitely not an image"),
        SimpleUploadedFile("half.png", image_bytes("PNG")[:60]),
        SimpleUploadedFile("script.png", b"<svg onload=alert(1)></svg>"),
    ],
)
def test_other_files_are_rejected(file):
    with pytest.raises(ValidationError) as exc:
        images.validate_image(file)
    assert exc.value.messages == ["Upload a PNG, JPG or WebP image."]


def test_files_over_5_mb_are_rejected():
    big = SimpleUploadedFile("big.png", image_bytes("PNG"))
    big.size = images.MAX_BYTES + 1
    with pytest.raises(ValidationError) as exc:
        images.validate_image(big)
    assert exc.value.messages == ["Upload an image under 5 MB."]


def test_reencoding_drops_metadata():
    exif = Image.Exif()
    exif[0x010E] = "secret GPS-ish note"  # ImageDescription
    original = upload("photo.jpg", "JPEG", exif=exif.tobytes())
    with Image.open(original) as img:
        assert img.getexif().get(0x010E) == "secret GPS-ish note"
    original.seek(0)

    clean = images.reencode(original)
    with Image.open(io.BytesIO(clean.read())) as img:
        assert 0x010E not in img.getexif()
