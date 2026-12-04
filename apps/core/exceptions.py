from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import Throttled
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.serializers import as_serializer_error
from rest_framework.views import exception_handler as drf_exception_handler


def exception_handler(exc, context):
    """DRF's handler, plus:
    - Django ValidationErrors raised by services become 400 {"field": ["message"]};
    - throttling gets a message a buyer can act on.
    """
    if isinstance(exc, DjangoValidationError):
        exc = DRFValidationError(detail=as_serializer_error(exc))
    if isinstance(exc, Throttled):
        exc.detail = (
            "Too many attempts. Wait a while and try again."
            if exc.wait and exc.wait > 90
            else "Too many attempts. Wait a minute and try again."
        )
    return drf_exception_handler(exc, context)
