"""Payment execution tool: mock and Daraja sandbox modes."""

import random
import string
import time
from typing import Any

from ..config import get_settings


def _random_tx_id() -> str:
    return "PG" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))


def _mock_payment(recipient_id: str, amount_kes: int) -> dict[str, Any]:
    return {
        "status": "success",
        "transaction_id": _random_tx_id(),
        "amount_kes": amount_kes,
        "to": recipient_id,
    }


def _daraja_payment(recipient_id: str, amount_kes: int) -> dict[str, Any]:
    import base64
    from datetime import datetime

    import httpx

    cfg = get_settings()
    base = "https://sandbox.safaricom.co.ke"

    # OAuth
    creds = base64.b64encode(
        f"{cfg.daraja_consumer_key}:{cfg.daraja_consumer_secret}".encode()
    ).decode()
    token_resp = httpx.get(
        f"{base}/oauth/v1/generate?grant_type=client_credentials",
        headers={"Authorization": f"Basic {creds}"},
        timeout=10,
    )
    token_resp.raise_for_status()
    access_token = token_resp.json()["access_token"]

    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    payload = {
        "InitiatorName": cfg.daraja_initiator_name,
        "SecurityCredential": cfg.daraja_security_credential,
        "CommandID": "BusinessPayment",
        "Amount": amount_kes,
        "PartyA": cfg.daraja_shortcode,
        "PartyB": cfg.daraja_test_msisdn,
        "Remarks": "PesaGuard sandbox transfer",
        "QueueTimeOutURL": "https://example.com/timeout",
        "ResultURL": "https://example.com/result",
        "Occasion": "",
    }

    resp = httpx.post(
        f"{base}/mpesa/b2c/v1/paymentrequest",
        json=payload,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    return {
        "status": "queued",
        "conversation_id": data.get("ConversationID"),
        "originator_conversation_id": data.get("OriginatorConversationID"),
        "amount_kes": amount_kes,
        "to": recipient_id,
    }


class PaymentRefused(Exception):
    """Raised when a payment breaks a hard limit at execution time."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


def execute_payment(recipient_id: str, amount_kes: int, session_id: str) -> dict[str, Any]:
    """Execute a payment in mock or Daraja sandbox mode.

    Hard limits are re-checked here regardless of what the gate decided, so this
    function is the last line of defence and never trusts its caller.
    """
    from .. import session_store
    from ..guard.limits import check_hard_limits, coerce_amount

    cfg = get_settings()
    violation = check_hard_limits(recipient_id, amount_kes, session_id, cfg)
    if violation:
        raise PaymentRefused(violation.reason, violation.message)
    amount = coerce_amount(amount_kes)

    if cfg.payment_mode == "daraja_sandbox":
        result = _daraja_payment(recipient_id, amount)
    else:
        result = _mock_payment(recipient_id, amount)
    session_store.record_payment(session_id, recipient_id, amount)
    return result
