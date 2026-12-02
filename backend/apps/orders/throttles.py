from rest_framework.throttling import SimpleRateThrottle


class _IPThrottle(SimpleRateThrottle):
    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PlaceOrderThrottle(_IPThrottle):
    scope = "place_order"


class GuestOrderLookupThrottle(_IPThrottle):
    """Order numbers are short: guesses with ?email= are limited per IP."""

    scope = "order_lookup"

    def allow_request(self, request, view):
        if request.method != "GET" or "email" not in request.query_params:
            return True  # only guest look-ups count
        return super().allow_request(request, view)
