from apps.catalog.models import ProductVariant
from apps.orders.models import Order
from apps.orders.tests.conftest import checkout

SASA = "https://sandbox.sasapay.test/api"
PAYSTACK = "https://api.paystack.co"


def place(api, shop, payment="mpesa", qty=1):
    """An order for the TV (196,800 + 300 delivery = 197,100), awaiting payment (no payment started yet)."""
    res = api.post("/api/orders/", checkout((shop["tv"], qty, ""), payment=payment), format="json")
    assert res.status_code == 201, res.json()
    return Order.objects.get(number=res.json()["number"])


def stock(shop) -> int:
    return ProductVariant.objects.get(pk=shop["tv"].pk).stock


def mock_sasapay(respx_mock, *, request=None, status=None):
    respx_mock.get(f"{SASA}/v1/auth/token/").respond(200, json={"access_token": "tok", "expires_in": 3600})
    respx_mock.post(f"{SASA}/v1/payments/request-payment/").respond(
        200,
        json=request
        or {
            "status": True,
            "detail": "Request sent",
            "ResponseCode": "0",
            "CheckoutRequestID": "ws_CO_123",
            "MerchantRequestID": "mr_1",
            "CustomerMessage": "Check your phone",
        },
    )
    if status is not None:
        return respx_mock.post(f"{SASA}/v2/waas/transactions/status/").respond(200, json=status)
    return None


def paid_status(amount=197100, checkout_id="ws_CO_123"):
    return {"status": True, "data": {"ResultCode": "0", "ResultDesc": "Success", "Paid": True,
                                     "TransAmount": str(amount), "TransactionCode": "SLK1234ABC",
                                     "CheckoutRequestID": checkout_id}}  # fmt: skip


def failed_status(code="1032", desc="Request cancelled by user"):
    return {"status": True, "data": {"ResultCode": code, "ResultDesc": desc, "Paid": False,
                                     "CheckoutRequestID": "ws_CO_123"}}  # fmt: skip
