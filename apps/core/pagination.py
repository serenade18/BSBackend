from rest_framework.pagination import PageNumberPagination


class Standard(PageNumberPagination):
    """15 per page: {count, next, previous, results}. Admin lists and /api/orders/ only."""

    page_size = 15
