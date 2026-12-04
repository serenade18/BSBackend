"""python manage.py runsite [addrport]: the whole site on one address.

Starts the built store (frontend/dist/server.js, from `npm run build:backend` in bigstore-ecommerce) on
STOREFRONT_URL's port, then Django's runserver, which passes every non-/api path to it
(apps/core/storefront.py). http://127.0.0.1:8000/ is the store, /api/ the API. Ctrl-C stops both.
"""

import atexit
import os
import shutil
import signal
import subprocess
import sys
from urllib.parse import urlsplit

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

DIST = settings.BASE_DIR / "frontend" / "dist"


class Command(BaseCommand):
    help = "Run the API and the built store together on one address (default 127.0.0.1:8000)."

    def add_arguments(self, parser):
        parser.add_argument("addrport", nargs="?", default="127.0.0.1:8000", help="Django's address, like runserver")

    def handle(self, *args, addrport: str, **options):
        if not settings.STOREFRONT_URL:
            raise CommandError("Set STOREFRONT_URL (like http://127.0.0.1:3001): where the store's server listens.")
        # runserver's reloader runs this command again in a child process: start the store only once
        if os.environ.get("RUN_MAIN") != "true":
            self._start_store(addrport)
        call_command("runserver", addrport)

    def _start_store(self, addrport: str) -> None:
        if not (DIST / "server.js").exists():
            raise CommandError(
                "No store build in frontend/dist. In bigstore-ecommerce run: NEXT_PUBLIC_API_URL= npm run build:backend"
            )
        node = shutil.which("node")
        if not node:
            raise CommandError("Node.js isn't installed (or not on PATH); the store needs Node 18.18 or newer.")
        store = urlsplit(settings.STOREFRONT_URL)
        port = addrport.rsplit(":", 1)[-1] if ":" in addrport else addrport
        env = {
            **os.environ,
            "PORT": str(store.port or 3001),
            "HOSTNAME": store.hostname or "127.0.0.1",
            "NODE_ENV": "production",
            # the store's server renders pages from the API: straight to this runserver
            "API_INTERNAL_URL": os.environ.get("API_INTERNAL_URL", f"http://127.0.0.1:{port}"),
        }
        process = subprocess.Popen([node, "server.js"], cwd=DIST, env=env)  # noqa: S603 (our own build)
        atexit.register(process.terminate)  # Ctrl-C and normal exits

        def stop(signum, frame):  # `kill`: atexit doesn't run on SIGTERM
            process.terminate()
            sys.exit(0)

        signal.signal(signal.SIGTERM, stop)
        host = addrport if ":" in addrport else f"127.0.0.1:{addrport}"
        self.stdout.write(self.style.SUCCESS(f"Store started from frontend/dist on {settings.STOREFRONT_URL}"))
        self.stdout.write(f"The site: http://{host}/   The API: http://{host}/api/docs/")
