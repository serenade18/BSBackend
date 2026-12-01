"""Helpers that build small real images for upload tests."""

import io

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image


def image_bytes(fmt="PNG", size=(40, 30), mode="RGBA", exif: bytes | None = None) -> bytes:
    out = io.BytesIO()
    img = Image.new(mode, size, (16, 28, 53, 255) if mode == "RGBA" else (16, 28, 53))
    kwargs = {"exif": exif} if exif else {}
    img.save(out, format=fmt, **kwargs)
    return out.getvalue()


def upload(name="logo.png", fmt="PNG", **kwargs) -> SimpleUploadedFile:
    content_type = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}.get(fmt, "")
    mode = "RGB" if fmt == "JPEG" else kwargs.pop("mode", "RGBA")
    return SimpleUploadedFile(name, image_bytes(fmt, mode=mode, **kwargs), content_type=content_type)
