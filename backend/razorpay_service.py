import base64
import hashlib
import hmac
import json
import os
import secrets
import urllib.request
import urllib.error
from typing import Dict, Any


def get_razorpay_config() -> Dict[str, Any]:
    key_id = os.environ.get("RAZORPAY_KEY_ID", "").strip()
    key_secret = os.environ.get("RAZORPAY_KEY_SECRET", "").strip()
    configured = bool(key_id and key_secret and not key_id.startswith("rzp_test_placeholder"))
    return {
        "configured": configured,
        "mode": "live" if configured else "test",
        "key_id": key_id if configured else None,
        "cod_enabled": os.environ.get("ENABLE_COD", "true").lower() == "true",
        "cod_fee_inr": float(os.environ.get("COD_FEE_INR", "40")),
    }


def create_razorpay_order(amount_inr: float, receipt: str) -> Dict[str, Any]:
    """
    Creates a Razorpay order via REST API when credentials are configured.
    When credentials are absent, returns an explicit Test Mode order payload
    without faking a live payment.
    """
    cfg = get_razorpay_config()
    amount_paise = int(round(amount_inr * 100))

    if not cfg["configured"]:
        return {
            "mode": "test",
            "configured": False,
            "gateway_order_id": f"order_test_{secrets.token_hex(8)}",
            "amount_paise": amount_paise,
            "currency": "INR",
            "key_id": None,
            "notice": "Razorpay credentials not configured. Running in explicit Test Mode.",
        }

    key_id = os.environ["RAZORPAY_KEY_ID"].strip()
    key_secret = os.environ["RAZORPAY_KEY_SECRET"].strip()
    auth_bytes = f"{key_id}:{key_secret}".encode("utf-8")
    auth_header = "Basic " + base64.b64encode(auth_bytes).decode("ascii")

    payload = json.dumps({
        "amount": amount_paise,
        "currency": "INR",
        "receipt": receipt,
        "payment_capture": 1,
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.razorpay.com/v1/orders",
        data=payload,
        headers={
            "Authorization": auth_header,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return {
                "mode": "live",
                "configured": True,
                "gateway_order_id": data["id"],
                "amount_paise": data["amount"],
                "currency": data["currency"],
                "key_id": key_id,
            }
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Razorpay API error ({e.code}): {err_body}")


def verify_razorpay_signature(gateway_order_id: str, gateway_payment_id: str, gateway_signature: str) -> Dict[str, Any]:
    """
    Verifies Razorpay payment signature using HMAC-SHA256 in live mode.
    In Test Mode (no secret configured), records explicit test-mode verification
    rather than claiming live settlement.
    """
    cfg = get_razorpay_config()
    if not cfg["configured"]:
        if not gateway_order_id.startswith("order_test_"):
            return {"valid": False, "mode": "test", "reason": "Invalid test order ID"}
        return {
            "valid": True,
            "mode": "test",
            "status": "test_verified",
            "notice": "Verified in Test Mode only (no live Razorpay credentials configured).",
        }

    key_secret = os.environ["RAZORPAY_KEY_SECRET"].strip()
    msg = f"{gateway_order_id}|{gateway_payment_id}".encode("utf-8")
    expected = hmac.new(key_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    is_valid = hmac.compare_digest(expected, gateway_signature or "")
    return {
        "valid": is_valid,
        "mode": "live",
        "status": "paid" if is_valid else "failed",
        "reason": None if is_valid else "Razorpay HMAC signature mismatch",
    }
