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
]
