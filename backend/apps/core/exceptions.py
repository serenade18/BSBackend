from rest_framework.exceptions import Throttled
from rest_framework.views import exception_handler as drf_exception_handler


def exception_handler(exc, context):
    """DRF's handler, with a throttling message a buyer can act on."""
    if isinstance(exc, Throttled):
        wait = exc.wait
        if wait and wait > 90:
            exc.detail = "Too many attempts. Wait a while and try again."
        else:
            exc.detail = "Too many attempts. Wait a minute and try again."
    return drf_exception_handler(exc, context)
