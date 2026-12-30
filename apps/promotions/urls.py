from django.urls import path

from . import views

urlpatterns = [
    path("coupons/check/", views.CouponCheckView.as_view(), name="coupon-check"),
    path("admin/coupons/", views.AdminCouponListView.as_view(), name="admin-coupons"),
    path("admin/coupons/<int:pk>/", views.AdminCouponDetailView.as_view(), name="admin-coupon"),
    path("admin/deals/", views.AdminDealListView.as_view(), name="admin-deals"),
    path("admin/deals/<int:pk>/", views.AdminDealDetailView.as_view(), name="admin-deal"),
]
