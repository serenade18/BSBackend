from .base import *  # noqa: F403
from .base import env

DEBUG = env.bool("DJANGO_DEBUG", default=True)
AUTH_COOKIE_SECURE = env.bool("AUTH_COOKIE_SECURE", default=False)  # plain http on localhost
CSRF_COOKIE_SECURE = AUTH_COOKIE_SECURE
