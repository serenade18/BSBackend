from django.urls import path

from . import views

urlpatterns = [
    path("payments/sasapay/callback/<str:token>/", views.SasaPayCallbackView.as_view(), name="sasapay-callback"),
    path("payments/paystack/webhook/", views.paystack_webhook, name="paystack-webhook"),
    path("orders/<str:number>/pay/", views.RetryPaymentView.as_view(), name="order-pay"),
    path("dev/sasapay/<str:reference>/<str:outcome>/", views.DevSasaPayView.as_view(), name="dev-sasapay"),
    path("dev/paystack/<str:reference>/", views.dev_paystack_page, name="dev-paystack"),
]
