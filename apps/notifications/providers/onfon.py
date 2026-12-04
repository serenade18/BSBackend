"""Onfon Media SMS. https://www.docs.onfonmedia.co.ke/rest/sms/

POST {ONFON_BASE_URL}/SendBulkSMS with SenderId, MessageParameters [{Number, Text}], ApiKey and ClientId in
the JSON body (and an AccessKey header if the account needs one). ErrorCode 0 / "000" = accepted; Data holds
[{MobileNumber, MessageId}].
"""

import httpx

from apps.integrations import config

from .base import TIMEOUT, SendError

# Onfon's codes where trying again later can work; any other code is a setup or input problem.
TRANSIENT = {"006", "033", "034"}  # something went wrong, queue connection closed, can't create campaign now


class OnfonSms:
    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=TIMEOUT)

    def send(self, phone: str, text: str) -> str:
        headers = {"Content-Type": "application/json"}
        if config.get("ONFON_ACCESS_KEY"):
            headers["AccessKey"] = config.get("ONFON_ACCESS_KEY")
        body = {
            "SenderId": config.get("ONFON_SENDER_ID"),
            "IsUnicode": False,
            "IsFlash": False,
            "MessageParameters": [{"Number": phone, "Text": text}],
            "ApiKey": config.get("ONFON_API_KEY"),
            "ClientId": config.get("ONFON_CLIENT_ID"),
        }
        url = f"{config.get('ONFON_BASE_URL').rstrip('/')}/SendBulkSMS"
        try:
            res = self.client.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise SendError(f"Onfon unreachable: {type(exc).__name__}") from exc
        if res.status_code >= 500 or res.status_code == 429:
            raise SendError(f"Onfon HTTP {res.status_code}")
        try:
            data = res.json()
        except ValueError as exc:
            raise SendError(f"Onfon HTTP {res.status_code}: not JSON", permanent=res.status_code < 500) from exc

        code = str(data.get("ErrorCode", "")).strip().zfill(3)
        if code != "000":
            description = data.get("ErrorDescription") or "no description"
            raise SendError(f"Onfon error {code}: {description}", permanent=code not in TRANSIENT)
        for message in data.get("Data") or []:
            if message.get("MessageId"):
                return str(message["MessageId"])
        raise SendError("Onfon accepted the request but returned no message id", permanent=True)
