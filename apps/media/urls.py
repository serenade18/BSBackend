from django.urls import path

from . import views

urlpatterns = [
    path("admin/media/", views.MediaListView.as_view(), name="admin-media"),
    path("admin/media/<int:pk>/", views.MediaDetailView.as_view(), name="admin-media-item"),
    path("admin/media/<int:pk>/file/", views.MediaFileView.as_view(), name="admin-media-file"),
]
