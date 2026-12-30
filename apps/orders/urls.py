from django.urls import path

from . import views

urlpatterns = [
    path("settings/vat/", views.VatView.as_view(), name="vat"),
    path("admin/settings/vat/", views.AdminVatView.as_view(), name="admin-vat"),
    path("orders/", views.OrderListView.as_view(), name="orders"),
    path("orders/<str:number>/", views.OrderDetailView.as_view(), name="order"),
    path("orders/<str:number>/cancel/", views.OrderCancelView.as_view(), name="order-cancel"),
]
