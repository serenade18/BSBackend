from django.urls import path

from . import views

urlpatterns = [
    path("settings/delivery/", views.DeliveryRatesView.as_view(), name="delivery-rates"),
    path("delivery/quote/", views.QuoteView.as_view(), name="delivery-quote"),
    path("admin/settings/delivery/", views.AdminDeliveryRatesView.as_view(), name="admin-delivery-rates"),
]
