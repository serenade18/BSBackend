from django.urls import path

from . import admin_views

urlpatterns = [
    path("admin/notifications/", admin_views.AdminMessageListView.as_view(), name="admin-notifications"),
    path(
        "admin/notifications/<int:pk>/resend/",
        admin_views.AdminMessageResendView.as_view(),
        name="admin-notification-resend",
    ),
]
