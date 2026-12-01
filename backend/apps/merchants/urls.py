from django.urls import path

from . import views

urlpatterns = [
    path("admin/merchants/", views.AdminMerchantListView.as_view(), name="admin-merchants"),
    path("admin/merchants/<slug:slug>/", views.AdminMerchantDetailView.as_view(), name="admin-merchant"),
]
