import hmac
import json
import logging

from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.phone import normalize_phone
from apps.integrations import config
from apps.orders import services as orders
from apps.orders.models import Order
from apps.orders.serializers import MPESA_PHONE, OrderSerializer
from apps.orders.throttles import GuestOrderLookupThrottle, PlaceOrderThrottle

from . import services
from .models import Payment
from .providers import fake
from .providers.paystack import valid_signature
from .providers.sasapay import _pick

logger = logging.getLogger(__name__)


class ProviderCallbackView(APIView):
    """No session, no CSRF (DRF views without authentication skip it): providers call these.
    Plain parsers: the provider's own field names (CheckoutRequestID…) are kept as sent."""

    authentication_classes = []
    permission_classes = []
    throttle_classes = []
    parser_classes = [JSONParser, FormParser]


@extend_schema(exclude=True)
class SasaPayCallbackView(ProviderCallbackView):
    """POST /api/payments/sasapay/callback/<token>/. SasaPay signs nothing, so the body is only a hint:
    it is stored, and the payment is confirmed with SasaPay's status API."""

    def post(self, request, token):
        expected = config.get("SASAPAY_CALLBACK_TOKEN")
        if not expected or not hmac.compare_digest(token.encode(), expected.encode()):
            raise Http404
        body = request.data if isinstance(request.data, dict) else {}
        checkout_id = _pick(body, "CheckoutRequestID", "checkoutRequestId") or _pick(
            body.get("data") or {}, "CheckoutRequestID", "checkoutRequestId"
        )
        payment = Payment.objects.filter(provider=Payment.Provider.SASAPAY, provider_request_id=checkout_id).first()
        if payment is None:
            logger.warning("SasaPay callback for an unknown CheckoutRequestID %r", checkout_id)
            return Response({"ResultCode": 0, "ResultDesc": "Accepted"})
        Payment.objects.filter(pk=payment.pk).update(raw_callback=body)
        services.confirm_payment(payment)  # one quick status call; Beat retries if it fails
        return Response({"ResultCode": 0, "ResultDesc": "Accepted"})


@extend_schema(exclude=True)
@csrf_exempt
def paystack_webhook(request):
    """POST /api/payments/paystack/webhook/: HMAC-SHA512 signature on the raw body, then verify."""
    if request.method != "POST":
        return HttpResponse(status=405)
    if not valid_signature(request.body, request.headers.get("x-paystack-signature")):
        return HttpResponse(status=401)
    try:
        event = json.loads(request.body)
    except ValueError:
        return HttpResponse(status=400)
    if event.get("event") in ("charge.success", "charge.failed"):
        reference = (event.get("data") or {}).get("reference")
        payment = Payment.objects.filter(provider=Payment.Provider.PAYSTACK, reference=reference).first()
        if payment is None:
            logger.warning("Paystack webhook for an unknown reference %r", reference)
        else:
            Payment.objects.filter(pk=payment.pk).update(raw_callback=event)
            services.confirm_payment(payment)
    return HttpResponse(status=200)


# ---- Retry --------------------------------------------------------------------------------------


class RetrySerializer(serializers.Serializer):
    method = serializers.ChoiceField(
        choices=Order.PaymentMethod.values, error_messages={"invalid_choice": "Choose M-Pesa or card."}
    )
    phone = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=32, default="")

    def validate(self, attrs):
        if attrs["method"] == "mpesa":
            phone = normalize_phone(attrs.get("phone") or "")
            if not phone:
                raise serializers.ValidationError({"phone": [MPESA_PHONE]})
            attrs["phone"] = phone
        else:
            attrs["phone"] = ""
        return attrs


@extend_schema(tags=["orders"])
class RetryPaymentView(APIView):
    """POST /api/orders/{number}/pay/ {method, phone}: pay again after a failed payment.
    The owner, or a guest passing ?email= (as for reading the order)."""

    permission_classes = []
    throttle_classes = [PlaceOrderThrottle, GuestOrderLookupThrottle]

    @extend_schema(
        request=RetrySerializer, responses={200: OrderSerializer, 400: OpenApiResponse(description="Errors")}
    )
    def post(self, request, number):
        order = orders.find_for_viewer(
            number, request.user, request.query_params.get("email"), request.query_params.get("k")
        )
        if order is None:
            raise Http404
        data = RetrySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.retry(order, data.validated_data["method"], data.validated_data["phone"])
        order = orders.find_for_viewer(
            number, request.user, request.query_params.get("email"), request.query_params.get("k")
        )
        return Response(OrderSerializer(order, context={"request": request}).data, status=status.HTTP_200_OK)


# ---- Development only (PAYMENTS_BACKEND=fake) ------------------------------------------------------


def _fake_only():
    if config.get("PAYMENTS_BACKEND") != "fake":
        raise Http404


@extend_schema(exclude=True)
class DevSasaPayView(ProviderCallbackView):
    """POST /api/dev/sasapay/{reference}/succeed|fail: the buyer answers the (fake) M-Pesa prompt,
    then SasaPay's callback arrives."""

    def post(self, request, reference, outcome):
        _fake_only()
        payment = Payment.objects.filter(reference=reference, provider=Payment.Provider.SASAPAY).first()
        if payment is None or outcome not in ("succeed", "fail"):
            raise Http404
        fake.set_outcome(reference, "paid" if outcome == "succeed" else "cancelled")
        services.confirm_payment(payment)
        payment.refresh_from_db()
        return Response({"reference": reference, "status": payment.status})


@csrf_exempt
def dev_paystack_page(request, reference):
    """GET: a stand-in for Paystack's hosted page. POST (Pay / Fail): record the outcome and send the
    buyer back to the store's confirmation page, as Paystack does."""
    _fake_only()
    payment = (
        Payment.objects.filter(reference=reference, provider=Payment.Provider.PAYSTACK).select_related("order").first()
    )
    if payment is None:
        raise Http404
    if request.method == "POST":
        fake.set_outcome(reference, "paid" if request.POST.get("outcome") == "pay" else "failed")
        return HttpResponseRedirect(f"{services.paystack_callback_url(payment.order)}&reference={reference}")
    return render(request, "payments/dev_paystack.html", {"payment": payment})
