import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "bigstore.settings.dev")

app = Celery("bigstore")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
