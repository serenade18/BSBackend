"""What each staff role can open in /admin.

Every /api/admin/ path belongs to an area (by its longest matching prefix below). A role opens the areas
listed for it; some roles may also read (GET) an area they can't change. Paths that aren't listed are for
administrators only, so a new admin endpoint is closed until it's given an area here.
"""

from django.conf import settings
from rest_framework.permissions import SAFE_METHODS, BasePermission

from .models import StaffRole

R = StaffRole

EVERYONE = "everyone"  # signed-in staff of any role: their own session and the dashboard
ORDERS = "orders"
CATALOGUE = "catalogue"
MARKETING = "marketing"
MEDIA = "media"  # the image library: whoever edits products or the home page picks images from it
ADMIN = "admin"

PREFIXES: dict[str, str] = {
    "/api/admin/auth/": EVERYONE,
    "/api/admin/dashboard/": EVERYONE,
    "/api/admin/orders/": ORDERS,
    "/api/admin/customers/": ORDERS,
    "/api/admin/payments/": ORDERS,
    "/api/admin/notifications/": ORDERS,
    "/api/admin/products/": CATALOGUE,
    "/api/admin/categories/": CATALOGUE,
    "/api/admin/brands/": CATALOGUE,
    "/api/admin/reviews/": CATALOGUE,
    "/api/admin/catalog-summary/": CATALOGUE,
    "/api/admin/merchants/": CATALOGUE,
    "/api/admin/merchants/payouts/": ADMIN,
    "/api/admin/hero-slides/": MARKETING,
    "/api/admin/promo-banners/": MARKETING,
    "/api/admin/category-tiles/": MARKETING,
    "/api/admin/brand-strip/": MARKETING,
    "/api/admin/news-posts/": MARKETING,
    "/api/admin/coupons/": MARKETING,
    "/api/admin/deals/": MARKETING,
    "/api/admin/alerts/": MARKETING,
    "/api/admin/media/": MEDIA,
    "/api/admin/reports/": ADMIN,
    "/api/admin/settings/": ADMIN,
    "/api/admin/pickup-points/": ADMIN,
    "/api/admin/site/": ADMIN,
    "/api/admin/pages/": ADMIN,
    "/api/admin/staff/": ADMIN,
    "/api/admin/integrations/": ADMIN,  # service keys: SasaPay, Paystack, Resend, Onfon, Google
}
_ORDERED = sorted(PREFIXES.items(), key=lambda kv: len(kv[0]), reverse=True)

# role -> areas it can change; READS: areas it can also look at
CAN_CHANGE: dict[str, set[str]] = {
    R.ADMIN: {EVERYONE, ORDERS, CATALOGUE, MARKETING, MEDIA, ADMIN},
    R.ORDERS: {EVERYONE, ORDERS},
    R.CATALOGUE: {EVERYONE, CATALOGUE, MEDIA},
    R.MARKETING: {EVERYONE, MARKETING, MEDIA},
}
CAN_READ: dict[str, set[str]] = {
    R.ORDERS: {CATALOGUE},  # look up a product or store while answering a buyer
    R.MARKETING: {CATALOGUE},  # pick categories and products for tiles and banners
}

# What the /admin menu shows per role (the frontend hides the rest)
SECTIONS: dict[str, list[str]] = {
    R.ADMIN: ["dashboard", "orders", "products", "merchants", "customers", "payments", "promotions", "marketing",
              "news",              "media", "website", "reports", "messages", "staff"],
    R.ORDERS: ["dashboard", "orders", "customers", "payments", "messages"],
    R.CATALOGUE: ["dashboard", "products", "merchants", "media"],
    R.MARKETING: ["dashboard", "promotions", "marketing", "news", "media"],
}  # fmt: skip

MARKETPLACE_ONLY = {"merchants"}  # stores, commission and payouts: hidden while Bigstore is the only seller


def sections(role: str) -> list[str]:
    return [s for s in SECTIONS.get(role, []) if settings.MARKETPLACE or s not in MARKETPLACE_ONLY]


NOT_FOR_ROLE = "Your role can't open this. Ask an administrator."


def area_of(path: str) -> str:
    for prefix, area in _ORDERED:
        if path.startswith(prefix):
            return area
    return ADMIN


def allowed(role: str, path: str, method: str) -> bool:
    area = area_of(path)
    if area in CAN_CHANGE.get(role, set()):
        return True
    return method in SAFE_METHODS and area in CAN_READ.get(role, set())


class HasStaffRole(BasePermission):
    """After IsStaff: the account's role opens this path."""

    message = NOT_FOR_ROLE

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and allowed(user.staff_role, request.path, request.method))
