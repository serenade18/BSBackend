from django.urls import path

from . import views

urlpatterns = [
    path("home/", views.HomeView.as_view(), name="home"),
    # /admin (staff only)
    path("admin/hero-slides/", views.AdminHeroSlideListView.as_view(), name="admin-hero-slides"),
    path("admin/hero-slides/order/", views.AdminHeroSlideOrderView.as_view(), name="admin-hero-slides-order"),
    path("admin/hero-slides/<int:pk>/", views.AdminHeroSlideDetailView.as_view(), name="admin-hero-slide"),
    path("admin/promo-banners/", views.AdminPromoBannerListView.as_view(), name="admin-promo-banners"),
    path("admin/promo-banners/order/", views.AdminPromoBannerOrderView.as_view(), name="admin-promo-banners-order"),
    path("admin/promo-banners/<int:pk>/", views.AdminPromoBannerDetailView.as_view(), name="admin-promo-banner"),
    path("admin/category-tiles/", views.AdminCategoryTileListView.as_view(), name="admin-category-tiles"),
    path("admin/category-tiles/order/", views.AdminCategoryTileOrderView.as_view(), name="admin-category-tiles-order"),
    path("admin/category-tiles/<int:pk>/", views.AdminCategoryTileDetailView.as_view(), name="admin-category-tile"),
    path(
        "admin/category-tiles/<int:tile_pk>/images/", views.AdminTileImageListView.as_view(), name="admin-tile-images"
    ),
    path(
        "admin/category-tiles/<int:tile_pk>/images/<int:pk>/",
        views.AdminTileImageDetailView.as_view(),
        name="admin-tile-image",
    ),
    path("admin/brand-strip/", views.AdminBrandListView.as_view(), name="admin-brand-strip"),
    path("admin/brand-strip/order/", views.AdminBrandOrderView.as_view(), name="admin-brand-strip-order"),
    path("admin/brand-strip/<int:pk>/", views.AdminBrandDetailView.as_view(), name="admin-brand-strip-item"),
    path("admin/news-posts/", views.AdminNewsPostListView.as_view(), name="admin-news-posts"),
    path("admin/news-posts/<int:pk>/", views.AdminNewsPostDetailView.as_view(), name="admin-news-post"),
]
