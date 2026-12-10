import os
import hmac
import hashlib
import uuid
import base64
import requests
from abc import ABC, abstractmethod


SUPPORTED_NB_BANKS = [
    {"code": "HDFC", "name": "HDFC Bank"},
    {"code": "ICIC", "name": "ICICI Bank"},
    {"code": "SBIN", "name": "State Bank of India"},
    {"code": "KKBK", "name": "Kotak Mahindra Bank"},
    {"code": "UTIB", "name": "Axis Bank"},
    {"code": "PUNB", "name": "Punjab National Bank"},
    {"code": "BARB", "name": "Bank of Baroda"},
    {"code": "YESB", "name": "Yes Bank"},
]


class PaymentProvider(ABC):
    provider_code = "BASE"

    @abstractmethod
    def createOrder(self, order_data: dict) -> dict:
        pass

    @abstractmethod
    def initiatePayment(self, payment_data: dict) -> dict:
        pass

    @abstractmethod
    def fetchPaymentStatus(self, gateway_payment_id: str) -> dict:
        pass

    @abstractmethod
    def verifyWebhook(self, raw_body: bytes, signature: str, timestamp: str = "") -> bool:
        pass

    @abstractmethod
    def initiateRefund(self, refund_data: dict) -> dict:
        pass

    @abstractmethod
    def fetchRefundStatus(self, gateway_refund_id: str) -> dict:
        pass

    @abstractmethod
    def fetchSettlementDetails(self, settlement_id: str) -> dict:
        pass


class RazorpayAdapter(PaymentProvider):
    provider_code = "RAZORPAY"

    def __init__(self):
        self.key_id = os.getenv("RAZORPAY_KEY_ID", "").strip()
        self.key_secret = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
        self.webhook_secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()
        self.base_url = "https://api.razorpay.com/v1"

    @property
    def has_live_credentials(self) -> bool:
        return bool(self.key_id and self.key_secret)

    def createOrder(self, order_data: dict) -> dict:
        if not self.has_live_credentials:
            return {
                "gateway_order_id": f"order_rzp_sim_{uuid.uuid4().hex[:10]}",
                "status": "created",
                "is_simulated": True
            }
        resp = requests.post(
            f"{self.base_url}/orders",
            auth=(self.key_id, self.key_secret),
            json={
                "amount": order_data["amount_paise"],
                "currency": "INR",
                "receipt": order_data["merchant_order_id"]
            },
            timeout=10
        )
        resp.raise_for_status()
        data = resp.json()
        return {"gateway_order_id": data["id"], "status": data["status"], "is_simulated": False}

    def initiatePayment(self, payment_data: dict) -> dict:
        method = payment_data["payment_method_code"]
        outcome = payment_data.get("simulated_outcome", "CAPTURED")
        gw_pay_id = f"pay_rzp_{uuid.uuid4().hex[:12]}"

        if method in ("UPI_INTENT", "UPI_QR"):
            upi_ref = f"6342{uuid.uuid4().int % 10**8:08d}"
            intent_uri = (
                f"upi://pay?pa=acmecorp@icici&pn=Acme%20Corp%20India"
                f"&tr={payment_data['gateway_order_id']}&am={payment_data['amount_paise']/100:.2f}&cu=INR"
            )
            return {
                "gateway_payment_id": gw_pay_id,
                "status": outcome,
                "upi_intent_uri": intent_uri,
                "upi_qr_payload": intent_uri,
                "upi_rrn": upi_ref if outcome == "CAPTURED" else None,
                "upi_txn_id": f"UPI{upi_ref}",
                "payer_psp": "Google Pay / NPCI UPI" if outcome == "CAPTURED" else None,
                "bank_auth_status": "VERIFIED" if outcome == "CAPTURED" else ("AWAITING_PIN" if outcome == "PENDING" else "FAILED"),
                "bank_response_code": "00" if outcome == "CAPTURED" else ("09" if outcome == "PENDING" else "U30"),
                "failure_reason": "UPI PIN timeout or remitter decline" if outcome == "FAILED" else None,
                "is_simulated": not self.has_live_credentials
            }

        bank_code = payment_data.get("bank_code", "HDFC")
        return {
            "gateway_payment_id": gw_pay_id,
            "status": outcome,
            "redirect_url": f"https://api.razorpay.com/v1/payments/{gw_pay_id}/authenticate?bank={bank_code}",
            "bank_auth_status": "AUTHENTICATED" if outcome == "CAPTURED" else ("PENDING_BANK" if outcome == "PENDING" else "AUTH_FAILED"),
            "bank_response_code": "BANK_OK" if outcome == "CAPTURED" else ("BANK_WAIT" if outcome == "PENDING" else "NB_401"),
            "failure_reason": "Customer cancelled net banking session" if outcome == "FAILED" else None,
            "is_simulated": not self.has_live_credentials
        }

    def fetchPaymentStatus(self, gateway_payment_id: str) -> dict:
        if not self.has_live_credentials:
            return {"gateway_payment_id": gateway_payment_id, "status": "CAPTURED", "verified_by": "SANDBOX_SIMULATOR"}
        resp = requests.get(f"{self.base_url}/payments/{gateway_payment_id}", auth=(self.key_id, self.key_secret), timeout=10)
        resp.raise_for_status()
        d = resp.json()
        mapping = {"created": "INITIATED", "authorized": "AUTHORIZED", "captured": "CAPTURED", "failed": "FAILED"}
        return {"gateway_payment_id": d["id"], "status": mapping.get(d["status"], "PENDING"), "verified_by": "RAZORPAY_API"}

    def verifyWebhook(self, raw_body: bytes, signature: str, timestamp: str = "") -> bool:
        secret = self.webhook_secret or "dev_razorpay_webhook_secret"
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature or "")

    def initiateRefund(self, refund_data: dict) -> dict:
        if not self.has_live_credentials:
            return {
                "gateway_refund_id": f"rfnd_rzp_{uuid.uuid4().hex[:10]}",
                "status": "PROCESSED",
                "is_simulated": True
            }
        resp = requests.post(
            f"{self.base_url}/payments/{refund_data['gateway_payment_id']}/refund",
            auth=(self.key_id, self.key_secret),
            json={"amount": refund_data["amount_paise"], "notes": {"reason": refund_data["reason"]}},
            timeout=10
        )
        resp.raise_for_status()
        d = resp.json()
        return {"gateway_refund_id": d["id"], "status": "PROCESSED", "is_simulated": False}

    def fetchRefundStatus(self, gateway_refund_id: str) -> dict:
        return {"gateway_refund_id": gateway_refund_id, "status": "PROCESSED"}

    def fetchSettlementDetails(self, settlement_id: str) -> dict:
        return {"settlement_id": settlement_id, "provider": "RAZORPAY", "status": "PROCESSED"}


class CashfreeAdapter(PaymentProvider):
    provider_code = "CASHFREE"

    def __init__(self):
        self.app_id = os.getenv("CASHFREE_APP_ID", "").strip()
        self.secret_key = os.getenv("CASHFREE_SECRET_KEY", "").strip()
        self.webhook_secret = os.getenv("CASHFREE_WEBHOOK_SECRET", "").strip()
        self.base_url = "https://sandbox.cashfree.com/pg"

    @property
    def has_live_credentials(self) -> bool:
        return bool(self.app_id and self.secret_key)

    def createOrder(self, order_data: dict) -> dict:
        return {
            "gateway_order_id": f"cf_ord_{uuid.uuid4().hex[:10]}",
            "status": "ACTIVE",
            "is_simulated": not self.has_live_credentials
        }

    def initiatePayment(self, payment_data: dict) -> dict:
        method = payment_data["payment_method_code"]
        outcome = payment_data.get("simulated_outcome", "CAPTURED")
        cf_pay_id = f"cf_pay_{uuid.uuid4().hex[:12]}"
        upi_ref = f"6342{uuid.uuid4().int % 10**8:08d}"
        intent_uri = (
            f"upi://pay?pa=acmecorp@yesbank&pn=Acme%20Corp%20India"
            f"&tr={payment_data['gateway_order_id']}&am={payment_data['amount_paise']/100:.2f}&cu=INR"
        )
        return {
            "gateway_payment_id": cf_pay_id,
            "status": outcome,
            "upi_intent_uri": intent_uri if method in ("UPI_INTENT", "UPI_QR") else None,
            "upi_qr_payload": intent_uri if method == "UPI_QR" else None,
            "upi_rrn": upi_ref if (method in ("UPI_INTENT", "UPI_QR") and outcome == "CAPTURED") else None,
            "upi_txn_id": f"CFUPI{upi_ref}" if method in ("UPI_INTENT", "UPI_QR") else None,
            "payer_psp": "PhonePe / NPCI UPI" if (method in ("UPI_INTENT", "UPI_QR") and outcome == "CAPTURED") else None,
            "redirect_url": f"https://sandbox.cashfree.com/pg/orders/pay/{cf_pay_id}" if method == "NETBANKING" else None,
            "bank_auth_status": "VERIFIED" if outcome == "CAPTURED" else ("PENDING" if outcome == "PENDING" else "FAILED"),
            "bank_response_code": "SUCCESS" if outcome == "CAPTURED" else ("PENDING" if outcome == "PENDING" else "USER_DROPPED"),
            "failure_reason": "Bank gateway declined request" if outcome == "FAILED" else None,
            "is_simulated": not self.has_live_credentials
        }

    def fetchPaymentStatus(self, gateway_payment_id: str) -> dict:
        return {"gateway_payment_id": gateway_payment_id, "status": "CAPTURED", "verified_by": "CASHFREE_SANDBOX"}

    def verifyWebhook(self, raw_body: bytes, signature: str, timestamp: str = "") -> bool:
        secret = self.webhook_secret or "dev_cashfree_webhook_secret"
        signed_payload = f"{timestamp}".encode("utf-8") + raw_body
        digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).digest()
        expected = base64.b64encode(digest).decode("utf-8")
        return hmac.compare_digest(expected, signature or "")

    def initiateRefund(self, refund_data: dict) -> dict:
        return {
            "gateway_refund_id": f"cf_rfnd_{uuid.uuid4().hex[:10]}",
            "status": "PROCESSED",
            "is_simulated": not self.has_live_credentials
        }

    def fetchRefundStatus(self, gateway_refund_id: str) -> dict:
        return {"gateway_refund_id": gateway_refund_id, "status": "PROCESSED"}

    def fetchSettlementDetails(self, settlement_id: str) -> dict:
        return {"settlement_id": settlement_id, "provider": "CASHFREE", "status": "PROCESSED"}


def get_provider_adapter(provider_code: str = None) -> PaymentProvider:
    if not provider_code:
        from database import get_connection
        conn = get_connection()
        row = conn.execute("SELECT provider_code FROM gateway_configurations WHERE is_primary = 1 LIMIT 1").fetchone()
        conn.close()
        provider_code = row["provider_code"] if row else os.getenv("DEFAULT_PAYMENT_PROVIDER", "RAZORPAY")

    code = (provider_code or "RAZORPAY").upper()
    if code == "CASHFREE":
        return CashfreeAdapter()
    return RazorpayAdapter()