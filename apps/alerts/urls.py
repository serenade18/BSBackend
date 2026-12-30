from django.urls import path

from . import views

urlpatterns = [
    path("alerts/", views.AlertListView.as_view(), name="alerts"),
    path("alerts/<str:token>/", views.AlertView.as_view(), name="alert"),
    path("admin/alerts/", views.AdminDemandView.as_view(), name="admin-alerts"),
]
