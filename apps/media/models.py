"""The media library: every image staff upload in /admin, to pick again for any product, banner or logo.

Picking an image copies it into the item (items delete their own files when they're replaced or deleted),
so deleting a library image never breaks a page that uses it.
"""

from django.conf import settings
from django.db import models

from apps.core.fields import UploadedImageField
from apps.core.models import TimeStamped


class MediaFile(TimeStamped):
    file = UploadedImageField(upload_to="library/%Y/%m/", width_field="width", height_field="height")
    width = models.PositiveIntegerField(null=True, editable=False)
    height = models.PositiveIntegerField(null=True, editable=False)
    size = models.PositiveIntegerField(default=0, help_text="Bytes")
    name = models.CharField(max_length=150, help_text="The file's name when uploaded, for search")
    checksum = models.CharField(max_length=64, db_index=True, help_text="SHA-256 of the stored file: one copy each")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.name
