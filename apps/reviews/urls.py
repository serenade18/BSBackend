from django.urls import path

from . import views

urlpatterns = [
    path("products/<slug:slug>/reviews/", views.ProductReviewsView.as_view(), name="product-reviews"),
    path("orders/<str:number>/reviews/", views.OrderReviewsView.as_view(), name="order-reviews"),
    path("admin/reviews/", views.AdminReviewListView.as_view(), name="admin-reviews"),
    path("admin/reviews/<int:pk>/", views.AdminReviewView.as_view(), name="admin-review"),
]
