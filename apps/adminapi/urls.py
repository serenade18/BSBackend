from django.urls import path

from . import views

urlpatterns = [
    path("admin/dashboard/", views.DashboardView.as_view(), name="admin-dashboard"),
    path("admin/orders/", views.AdminOrderListView.as_view(), name="admin-orders"),
    path("admin/orders/export/", views.AdminOrderExportView.as_view(), name="admin-orders-export"),
    path("admin/orders/<str:number>/", views.AdminOrderDetailView.as_view(), name="admin-order"),
    path("admin/products/", views.AdminProductListView.as_view(), name="admin-products"),
    path("admin/products/export/", views.AdminProductExportView.as_view(), name="admin-products-export"),
    path("admin/products/bulk-delete/", views.AdminProductBulkDeleteView.as_view(), name="admin-products-bulk-delete"),
    path("admin/products/<slug:slug>/", views.AdminProductDetailView.as_view(), name="admin-product"),
    path("admin/products/<slug:slug>/sizes/", views.AdminProductSizeView.as_view(), name="admin-product-sizes"),
    path(
        "admin/products/<slug:slug>/duplicate/",
        views.AdminProductDuplicateView.as_view(),
        name="admin-product-duplicate",
    ),
    path("admin/customers/", views.AdminCustomerListView.as_view(), name="admin-customers"),
    path("admin/reports/", views.AdminReportView.as_view(), name="admin-reports"),
    path("admin/catalog-summary/", views.AdminCatalogSummaryView.as_view(), name="admin-catalog-summary"),
    path("admin/payments/", views.AdminPaymentListView.as_view(), name="admin-payments"),
]
