from django.urls import path

from . import views

urlpatterns = [
    path("categories/", views.CategoryListView.as_view(), name="categories"),
    path("categories/<slug:slug>/", views.CategoryDetailView.as_view(), name="category"),
    path("products/", views.ProductListView.as_view(), name="products"),
    path("products/<slug:slug>/", views.ProductDetailView.as_view(), name="product"),
]

# /admin (staff only): brands and categories. Products are under adminapi (/api/admin/products/).
from . import staff_views  # noqa: E402

urlpatterns += [
    path("admin/brands/", staff_views.AdminBrandListView.as_view(), name="admin-brands"),
    path("admin/brands/<slug:slug>/", staff_views.AdminBrandDetailView.as_view(), name="admin-brand"),
    path("admin/categories/", staff_views.AdminCategoryListView.as_view(), name="admin-categories"),
    path("admin/categories/order/", staff_views.AdminCategoryOrderView.as_view(), name="admin-categories-order"),
    path(
        "admin/categories/bulk-delete/",
        staff_views.AdminCategoryBulkDeleteView.as_view(),
        name="admin-categories-bulk-delete",
    ),
    path("admin/categories/<slug:slug>/", staff_views.AdminCategoryDetailView.as_view(), name="admin-category"),
    path(
        "admin/categories/<slug:slug>/hero-images/",
        staff_views.AdminCategoryHeroImageView.as_view(),
        name="admin-category-hero-images",
    ),
    path(
        "admin/categories/<slug:slug>/hero-images/<int:pk>/",
        staff_views.AdminCategoryHeroImageDetailView.as_view(),
        name="admin-category-hero-image",
    ),
]
