from django.urls import path

from . import views

urlpatterns = [
    path("admin/merchants/", views.AdminMerchantListView.as_view(), name="admin-merchants"),
    path("admin/merchants/payouts/", views.AdminPayoutView.as_view(), name="admin-payouts"),
    path("admin/merchants/payouts/history/", views.AdminPayoutHistoryView.as_view(), name="admin-payout-history"),
    path("admin/merchants/payouts/<int:pk>/", views.AdminPayoutDetailView.as_view(), name="admin-payout"),
    path("admin/merchants/payouts/statements/<slug:slug>/", views.AdminStatementView.as_view(), name="admin-statement"),
    path("admin/merchants/<slug:slug>/", views.AdminMerchantDetailView.as_view(), name="admin-merchant"),
]
