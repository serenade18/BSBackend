"""Image uploads: PNG, JPEG or WebP only, at most 5 MB, re-encoded with Pillow.

Re-encoding drops anything that isn't pixels (EXIF/GPS metadata, trailing payloads) before the file
is stored. Models keep the width and height (ImageField width_field/height_field) for the API's
{src, width, height, alt}.
"""

import io
from pathlib import PurePath

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, UnidentifiedImageError

MAX_BYTES = 5 * 1024 * 1024
FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}  # Pillow format -> file extension

TOO_BIG = "Upload an image under 5 MB."
WRONG_TYPE = "Upload a PNG, JPG or WebP image."


def _read_format(file) -> str:
    file.seek(0)
    try:
        with Image.open(file) as img:
            fmt = img.format
            img.verify()  # catches truncated or corrupt files
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise ValidationError(WRONG_TYPE, code="invalid_image") from exc
    finally:
        file.seek(0)
    if fmt not in FORMATS:
        raise ValidationError(WRONG_TYPE, code="invalid_image")
    return fmt


def validate_image(file) -> None:
    """Field validator: size first (cheap), then the real format from the bytes (not the file name)."""
    if file is None:
        return
    if file.size > MAX_BYTES:
        raise ValidationError(TOO_BIG, code="image_too_big")
    _read_format(file)


def pixel_size(file) -> tuple[int, int]:
    """(width, height) of an image that has already passed validate_image."""
    file.seek(0)
    try:
        with Image.open(file) as img:
            return img.size
    finally:
        file.seek(0)


def reencode(file) -> ContentFile:
    """A fresh copy of the image in the same format, without metadata, named <stem>.<ext>."""
    validate_image(file)
    fmt = _read_format(file)
    with Image.open(file) as img:
        img.load()
        if fmt == "JPEG" and img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        out = io.BytesIO()
        options = {"quality": 90, "optimize": True} if fmt in ("JPEG", "WEBP") else {"optimize": True}
        img.save(out, format=fmt, **options)
    file.seek(0)
    stem = PurePath(file.name or "image").stem or "image"
    return ContentFile(out.getvalue(), name=f"{stem}.{FORMATS[fmt]}")


def reencode_if_new(field_file) -> None:
    """Call from Model.save(): re-encode an image field's file when a new one has been assigned."""
    if field_file and not getattr(field_file, "_committed", True):
        clean = reencode(field_file.file)
        field_file.save(clean.name, clean, save=False)


def image_asset(field_file, alt: str, request=None, width: int | None = None, height: int | None = None) -> dict | None:
    """The frontend's ImageAsset: {src, width, height, alt}, with an absolute src."""
    if not field_file:
        return None
    src = field_file.url
    if request is not None and src.startswith("/"):
        src = request.build_absolute_uri(src)
    return {"src": src, "width": width, "height": height, "alt": alt}
