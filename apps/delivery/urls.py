from django.urls import path

from . import views

urlpatterns = [
    path("settings/delivery/", views.DeliveryRatesView.as_view(), name="delivery-rates"),
    path("delivery/quote/", views.QuoteView.as_view(), name="delivery-quote"),
    path("admin/settings/delivery/", views.AdminDeliveryRatesView.as_view(), name="admin-delivery-rates"),
    path("pickup-points/", views.PickupPointsView.as_view(), name="pickup-points"),
    path("settings/pay-on-delivery/", views.PayOnDeliveryView.as_view(), name="pay-on-delivery"),
    path("admin/settings/pay-on-delivery/", views.AdminPayOnDeliveryView.as_view(), name="admin-pay-on-delivery"),
    path("admin/pickup-points/", views.AdminPickupPointListView.as_view(), name="admin-pickup-points"),
    path("admin/pickup-points/import/", views.AdminPickupPointImportView.as_view(), name="admin-pickup-import"),
    path("admin/pickup-points/<int:pk>/", views.AdminPickupPointDetailView.as_view(), name="admin-pickup-point"),
]
