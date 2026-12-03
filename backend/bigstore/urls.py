from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("api/", include("apps.core.urls")),
    path("api/", include("apps.accounts.urls")),
    path("api/", include("apps.merchants.urls")),
    path("api/", include("apps.catalog.urls")),
    path("api/", include("apps.delivery.urls")),
    path("api/", include("apps.cart.urls")),
    path("api/", include("apps.payments.urls")),  # before orders: orders/<number>/pay/
    path("api/", include("apps.orders.urls")),
    path("api/", include("apps.adminapi.urls")),
    path("api/", include("apps.content.urls")),
    path("api/", include("apps.notifications.urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
