from django.urls import path

from . import views

urlpatterns = [path("admin/integrations/", views.IntegrationsView.as_view(), name="admin-integrations")]
