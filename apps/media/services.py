import hashlib
from pathlib import PurePath

from django.core.files.base import ContentFile
from django.db import transaction

from apps.core.images import pixel_size, reencode

from .models import MediaFile


def checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def add_file(upload, user=None) -> tuple[MediaFile, bool]:
    """Re-encode and store an upload. The same image uploaded again returns the copy already there.
    Returns (file, created)."""
    clean = reencode(upload)
    data = clean.read()
    digest = checksum(data)
    if existing := MediaFile.objects.filter(checksum=digest).first():
        return existing, False
    name = (PurePath(upload.name or "image").name or "image")[:150]
    width, height = pixel_size(clean)
    obj = MediaFile(name=name, size=len(data), checksum=digest, uploaded_by=user)
    obj.file.save(clean.name, ContentFile(data), save=False)  # already clean: no second re-encode
    obj.width, obj.height = width, height  # set after: assigning the file resets them
    obj.save()
    return obj, True


def delete_file(obj: MediaFile) -> None:
    """Delete a library image and, once that has committed, its file. Items that used it keep their own copy."""
    storage, name = obj.file.storage, obj.file.name
    with transaction.atomic():
        obj.delete()
        transaction.on_commit(lambda: storage.delete(name) if name else None)
