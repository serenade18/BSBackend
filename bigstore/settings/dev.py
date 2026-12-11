from .base import *  # noqa: F403
from .base import env

DEBUG = env.bool("DJANGO_DEBUG", default=True)
# localhost, 127.0.0.1 and ::1 all reach runserver; DJANGO_ALLOWED_HOSTS in .env replaces this list
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1", "[::1]"])
# http://127.0.0.1:8000/ is the store: `python manage.py runsite` starts it on this port (3001, so it doesn't
# clash with `npm run dev` on 3000)
STOREFRONT_URL = env("STOREFRONT_URL", default="http://127.0.0.1:3001")
STOREFRONT_INTERNAL_URL = env("STOREFRONT_INTERNAL_URL", default=STOREFRONT_URL)  # runsite passes REVALIDATE_SECRET on
AUTH_COOKIE_SECURE = env.bool("AUTH_COOKIE_SECURE", default=False)  # plain http on localhost
CSRF_COOKIE_SECURE = AUTH_COOKIE_SECURE
