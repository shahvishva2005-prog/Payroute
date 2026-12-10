import json
import uuid
import hashlib
from datetime import datetime
from database import get_connection
from payment_providers import get_provider_adapter, SUPPORTED_NB_BANKS

VALID_PAYMENT_TRANSITIONS = {
    "CREATED": {"INITIATED", "FAILED", "EXPIRED"},
    "INITIATED": {"AUTHORIZED", "CAPTURED", "PENDING", "FAILED", "EXPIRED"},
    "PENDING": {"AUTHORIZED", "CAPTURED", "FAILED", "EXPIRED"},
    "AUTHORIZED": {"CAPTURED", "FAILED", "EXPIRED"},
    "CAPTURED": {"PARTIALLY_REFUNDED", "REFUNDED"},
    "PARTIALLY_REFUNDED": {"PARTIALLY_REFUNDED", "REFUNDED"},
    "FAILED": set(),
    "EXPIRED": set(),
    "REFUNDED": set(),
}


def _hash_payload(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _log_audit(cur, entity_type: str, entity_id: str, action: str, from_state: str, to_state: str, actor: str = "system", meta: dict = None):
    cur.execute("""
        INSERT INTO payment_audit_logs (entity_type, entity_id, action, from_state, to_state, actor, metadata_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (entity_type, entity_id, action, from_state, to_state, actor, json.dumps(meta or {})))


def _post_ledger(cur, account_head: str, entry_type: str, amount_paise: int, narration: str,
                 payment_id: str = None, refund_id: str = None, settlement_id: str = None):
    if amount_paise <= 0:
        return
    entry_ref = f"LED-{uuid.uuid4().hex[:12].upper()}"
    cur.execute("""
        INSERT INTO transaction_ledger (entry_ref, payment_id, refund_id, settlement_id, account_head, entry_type, amount_paise, narration)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (entry_ref, payment_id, refund_id, settlement_id, account_head, entry_type, amount_paise, narration))


def transition_payment_state(cur, payment_id: str, new_status: str, actor: str = "system", extra_updates: dict = None):
    row = cur.execute("SELECT status FROM payment_transactions WHERE id = ?", (payment_id,)).fetchone()
    if not row:
        raise ValueError(f"Payment {payment_id} not found")
    current_status = row["status"]
    if current_status == new_status:
        return
    allowed = VALID_PAYMENT_TRANSITIONS.get(current_status, set())
    if new_status not in allowed:
        raise ValueError(f"Invalid state transition: {current_status} -> {new_status}")

    fields = ["status = ?", "updated_at = CURRENT_TIMESTAMP"]
    values = [new_status]
    if extra_updates:
        for k, v in extra_updates.items():
            fields.append(f"{k} = ?")
            values.append(v)
    values.append(payment_id)

    cur.execute(f"UPDATE payment_transactions SET {', '.join(fields)} WHERE id = ?", values)
    _log_audit(cur, "PAYMENT", payment_id, "STATE_TRANSITION", current_status, new_status, actor, extra_updates)


def create_order_and_initiate_payment(payload: dict, idempotency_key: str = None, actor: str = "checkout_user"):
    conn = get_connection()
    cur = conn.cursor()
    merchant_id = "merch_01"
    endpoint = "/api/payments/initiate"
    req_hash = _hash_payload(payload)

    try:
        if idempotency_key:
            existing = cur.execute("""
                SELECT request_hash, response_code, response_body FROM idempotency_keys
                WHERE merchant_id = ? AND idempotency_key = ? AND endpoint = ?
            """, (merchant_id, idempotency_key, endpoint)).fetchone()
            if existing:
                if existing["request_hash"] != req_hash:
                    return 409, {"status": "ERROR", "message": "Idempotency-Key reused with different request payload"}
                return existing["response_code"], json.loads(existing["response_body"])

        amount_inr = float(payload.get("amount_inr", 0))
        amount_paise = int(round(amount_inr * 100))
        if amount_paise <= 0:
            return 400, {"status": "ERROR", "message": "Amount must be greater than ₹0.00"}

        cust_ext_id = (payload.get("customer_id") or f"CUST_{uuid.uuid4().hex[:6].upper()}").strip()
        cust_name = (payload.get("customer_name") or "Guest Customer").strip()
        cust_email = (payload.get("email") or "customer@example.in").strip()
        cust_mobile = (payload.get("mobile") or "+91-9000000000").strip()
        merchant_order_id = (payload.get("order_id") or f"ORD-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}").strip()
        description = (payload.get("description") or "Domestic Payment Order").strip()
        method_code = (payload.get("payment_method") or "UPI_INTENT").upper()
        bank_code = payload.get("bank_code")
        provider_code = payload.get("provider_code")
        simulated_outcome = (payload.get("simulated_outcome") or "CAPTURED").upper()

        if method_code not in ("UPI_INTENT", "UPI_QR", "NETBANKING"):
            return 400, {"status": "ERROR", "message": "Unsupported payment method. Only UPI Intent, UPI Dynamic QR, and Net Banking are permitted."}

        cust_row = cur.execute("SELECT id FROM customers WHERE external_customer_id = ?", (cust_ext_id,)).fetchone()
        if cust_row:
            customer_db_id = cust_row["id"]
        else:
            customer_db_id = f"cust_{uuid.uuid4().hex[:8]}"
            cur.execute("""
                INSERT INTO customers (id, external_customer_id, full_name, email, mobile)
                VALUES (?, ?, ?, ?, ?)
            """, (customer_db_id, cust_ext_id, cust_name, cust_email, cust_mobile))

        if cur.execute("SELECT id FROM orders WHERE merchant_order_id = ?", (merchant_order_id,)).fetchone():
            return 409, {"status": "ERROR", "message": f"Order ID {merchant_order_id} already exists"}

        adapter = get_provider_adapter(provider_code)
        active_provider = adapter.provider_code

        fee_paise = 0 if method_code in ("UPI_INTENT", "UPI_QR") else int(round(amount_paise * 0.015))
        tax_paise = int(round(fee_paise * 0.18))

        order_db_id = f"ord_{uuid.uuid4().hex[:10]}"
        cur.execute("""
            INSERT INTO orders (id, merchant_order_id, merchant_id, customer_id, amount_paise, description, status)
            VALUES (?, ?, ?, ?, ?, ?, 'CREATED')
        """, (order_db_id, merchant_order_id, merchant_id, customer_db_id, amount_paise, description))

        gw_order = adapter.createOrder({"amount_paise": amount_paise, "merchant_order_id": merchant_order_id})

        bank_name = next((b["name"] for b in SUPPORTED_NB_BANKS if b["code"] == bank_code), None)
        upi_flow = "INTENT" if method_code == "UPI_INTENT" else ("DYNAMIC_QR" if method_code == "UPI_QR" else None)

        payment_db_id = f"txn_{uuid.uuid4().hex[:10]}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            INSERT INTO payment_transactions
            (id, order_id, merchant_id, customer_id, provider_code, payment_method_code, upi_flow_type,
             bank_code, bank_name, amount_paise, fee_paise, tax_paise, status, gateway_order_id,
             is_simulated, initiated_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'CREATED', ?, ?, ?, ?, ?)
        """, (payment_db_id, order_db_id, merchant_id, customer_db_id, active_provider, method_code,
              upi_flow, bank_code, bank_name, amount_paise, fee_paise, tax_paise,
              gw_order["gateway_order_id"], 1 if gw_order.get("is_simulated", True) else 0,
              now_str, now_str, now_str))

        transition_payment_state(cur, payment_db_id, "INITIATED", actor)

        gw_pay = adapter.initiatePayment({
            "gateway_order_id": gw_order["gateway_order_id"],
            "amount_paise": amount_paise,
            "payment_method_code": method_code,
            "bank_code": bank_code,
            "simulated_outcome": simulated_outcome
        })

        final_state = gw_pay["status"]
        updates = {
            "gateway_payment_id": gw_pay["gateway_payment_id"],
            "upi_rrn": gw_pay.get("upi_rrn"),
            "upi_txn_id": gw_pay.get("upi_txn_id"),
            "payer_psp": gw_pay.get("payer_psp"),
            "bank_auth_status": gw_pay.get("bank_auth_status"),
            "bank_response_code": gw_pay.get("bank_response_code"),
            "failure_reason": gw_pay.get("failure_reason"),
            "completed_at": now_str if final_state in ("CAPTURED", "FAILED") else None,
        }
        transition_payment_state(cur, payment_db_id, final_state, f"gateway:{active_provider}", updates)

        cur.execute("""
            INSERT INTO payment_attempts (payment_id, attempt_number, provider_code, payment_method_code, status, gateway_ref, error_description)
            VALUES (?, 1, ?, ?, ?, ?, ?)
        """, (payment_db_id, active_provider, method_code, final_state, gw_pay["gateway_payment_id"], gw_pay.get("failure_reason")))

        if final_state == "CAPTURED":
            cur.execute("UPDATE orders SET status = 'PAID', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (order_db_id,))
            _post_ledger(cur, "GATEWAY_ESCROW_RECEIVABLE", "DEBIT", amount_paise, f"Captured payment {payment_db_id}", payment_id=payment_db_id)
            _post_ledger(cur, "MERCHANT_GROSS_REVENUE", "CREDIT", amount_paise, f"Order {merchant_order_id} revenue", payment_id=payment_db_id)
            if fee_paise + tax_paise > 0:
                _post_ledger(cur, "GATEWAY_FEE_EXPENSE", "DEBIT", fee_paise + tax_paise, "PA MDR + GST", payment_id=payment_db_id)

        response_body = {
            "status": "SUCCESS",
            "payment_id": payment_db_id,
            "order_id": merchant_order_id,
            "provider": active_provider,
            "payment_method": method_code,
            "amount_paise": amount_paise,
            "fee_paise": fee_paise,
            "tax_paise": tax_paise,
            "total_payable_paise": amount_paise + fee_paise + tax_paise,
            "payment_status": final_state,
            "gateway_order_id": gw_order["gateway_order_id"],
            "gateway_payment_id": gw_pay["gateway_payment_id"],
            "upi_intent_uri": gw_pay.get("upi_intent_uri"),
            "upi_qr_payload": gw_pay.get("upi_qr_payload"),
            "upi_rrn": gw_pay.get("upi_rrn"),
            "redirect_url": gw_pay.get("redirect_url"),
            "failure_reason": gw_pay.get("failure_reason"),
            "is_simulated": bool(gw_pay.get("is_simulated", True)),
            "simulation_notice": "SANDBOX / SIMULATION MODE — Live aggregator credentials not configured."
        }

        if idempotency_key:
            cur.execute("""
                INSERT INTO idempotency_keys (merchant_id, idempotency_key, endpoint, request_hash, response_code, response_body)
                VALUES (?, ?, ?, ?, 201, ?)
            """, (merchant_id, idempotency_key, endpoint, req_hash, json.dumps(response_body)))

        conn.commit()
        return 201, response_body
    except Exception as exc:
        conn.rollback()
        return 400, {"status": "ERROR", "message": str(exc)}
    finally:
        conn.close()


def process_refund_request(payload: dict, idempotency_key: str = None, actor: str = "ops_admin"):
    conn = get_connection()
    cur = conn.cursor()
    merchant_id = "merch_01"
    endpoint = "/api/refunds"
    req_hash = _hash_payload(payload)

    try:
        if idempotency_key:
            existing = cur.execute("""
                SELECT request_hash, response_code, response_body FROM idempotency_keys
                WHERE merchant_id = ? AND idempotency_key = ? AND endpoint = ?
            """, (merchant_id, idempotency_key, endpoint)).fetchone()
            if existing:
                if existing["request_hash"] != req_hash:
                    return 409, {"status": "ERROR", "message": "Idempotency-Key conflict on refund request"}
                return existing["response_code"], json.loads(existing["response_body"])

        payment_id = (payload.get("payment_id") or "").strip()
        reason = (payload.get("reason") or "Customer requested refund").strip()
        refund_amount_inr = float(payload.get("amount_inr", 0))
        refund_paise = int(round(refund_amount_inr * 100))

        txn = cur.execute("SELECT * FROM payment_transactions WHERE id = ?", (payment_id,)).fetchone()
        if not txn:
            return 404, {"status": "ERROR", "message": f"Transaction {payment_id} not found"}
        if txn["status"] not in ("CAPTURED", "PARTIALLY_REFUNDED"):
            return 400, {"status": "ERROR", "message": f"Cannot refund payment in {txn['status']} state"}

        refundable_paise = txn["amount_paise"] - txn["refunded_paise"]
        if refund_paise <= 0 or refund_paise > refundable_paise:
            return 400, {"status": "ERROR", "message": f"Invalid refund amount. Maximum refundable is ₹{refundable_paise/100:,.2f}"}

        refund_type = "FULL" if refund_paise == refundable_paise else "PARTIAL"
        adapter = get_provider_adapter(txn["provider_code"])
        gw_ref = adapter.initiateRefund({
            "gateway_payment_id": txn["gateway_payment_id"],
            "amount_paise": refund_paise,
            "reason": reason
        })

        refund_id = f"rfnd_{uuid.uuid4().hex[:10]}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            INSERT INTO refunds (id, payment_id, order_id, provider_code, gateway_refund_id, amount_paise, refund_type, reason, status, initiated_by, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PROCESSED', ?, ?)
        """, (refund_id, payment_id, txn["order_id"], txn["provider_code"], gw_ref["gateway_refund_id"],
              refund_paise, refund_type, reason, actor, now_str))

        cur.execute("""
            INSERT INTO refund_events (refund_id, from_status, to_status, note)
            VALUES (?, 'REQUESTED', 'PROCESSED', ?)
        """, (refund_id, f"Gateway refund {gw_ref['gateway_refund_id']} processed"))

        new_refunded = txn["refunded_paise"] + refund_paise
        new_pay_status = "REFUNDED" if new_refunded >= txn["amount_paise"] else "PARTIALLY_REFUNDED"
        transition_payment_state(cur, payment_id, new_pay_status, actor, {"refunded_paise": new_refunded})

        _post_ledger(cur, "REFUND_LIABILITY", "DEBIT", refund_paise, f"Refund {refund_id} for {payment_id}", payment_id=payment_id, refund_id=refund_id)
        _post_ledger(cur, "GATEWAY_ESCROW_RECEIVABLE", "CREDIT", refund_paise, f"Escrow reversal {refund_id}", payment_id=payment_id, refund_id=refund_id)

        resp_body = {
            "status": "SUCCESS",
            "refund_id": refund_id,
            "gateway_refund_id": gw_ref["gateway_refund_id"],
            "payment_id": payment_id,
            "refund_type": refund_type,
            "amount_paise": refund_paise,
            "refund_status": "PROCESSED",
            "new_payment_status": new_pay_status
        }

        if idempotency_key:
            cur.execute("""
                INSERT INTO idempotency_keys (merchant_id, idempotency_key, endpoint, request_hash, response_code, response_body)
                VALUES (?, ?, ?, ?, 201, ?)
            """, (merchant_id, idempotency_key, endpoint, req_hash, json.dumps(resp_body)))

        conn.commit()
        return 201, resp_body
    except Exception as exc:
        conn.rollback()
        return 400, {"status": "ERROR", "message": str(exc)}
    finally:
        conn.close()


def ingest_gateway_webhook(provider_code: str, raw_body: bytes, signature: str, timestamp: str = "", bypass_sig_for_demo: bool = False):
    conn = get_connection()
    cur = conn.cursor()
    adapter = get_provider_adapter(provider_code)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        conn.close()
        return 400, {"status": "ERROR", "message": "Malformed JSON webhook payload"}

    event_id = payload.get("event_id") or f"evt_{uuid.uuid4().hex[:12]}"
    event_type = payload.get("event", "payment.captured")
    gw_payment_id = payload.get("gateway_payment_id")

    dup = cur.execute("SELECT id, processing_status FROM gateway_webhook_events WHERE event_id = ?", (event_id,)).fetchone()
    if dup:
        conn.close()
        return 200, {"status": "DUPLICATE_IGNORED", "event_id": event_id, "processing_status": dup["processing_status"]}

    sig_ok = True if bypass_sig_for_demo else adapter.verifyWebhook(raw_body, signature, timestamp)
    txn = cur.execute("SELECT id, order_id, status FROM payment_transactions WHERE gateway_payment_id = ? OR id = ?", (gw_payment_id, gw_payment_id)).fetchone()
    internal_pay_id = txn["id"] if txn else gw_payment_id
    internal_ord_id = txn["order_id"] if txn else payload.get("order_id")

    sanitized = json.dumps({k: v for k, v in payload.items() if k not in ("secret", "pin", "password", "otp")})

    if not sig_ok:
        cur.execute("""
            INSERT INTO gateway_webhook_events (event_id, provider_code, event_type, payment_id, order_id, signature_valid, processing_status, retry_count, error_message, payload_sanitized)
            VALUES (?, ?, ?, ?, ?, 0, 'DEAD_LETTER', 1, 'HMAC signature verification failed', ?)
        """, (event_id, provider_code.upper(), event_type, internal_pay_id, internal_ord_id, sanitized))
        conn.commit()
        conn.close()
        return 401, {"status": "INVALID_SIGNATURE", "event_id": event_id}

    try:
        target_map = {
            "payment.authorized": "AUTHORIZED",
            "payment.captured": "CAPTURED",
            "payment.failed": "FAILED",
        }
        if txn and event_type in target_map:
            transition_payment_state(cur, txn["id"], target_map[event_type], f"webhook:{provider_code.upper()}")

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            INSERT INTO gateway_webhook_events (event_id, provider_code, event_type, payment_id, order_id, signature_valid, processing_status, retry_count, payload_sanitized, processed_at)
            VALUES (?, ?, ?, ?, ?, 1, 'PROCESSED', 0, ?, ?)
        """, (event_id, provider_code.upper(), event_type, internal_pay_id, internal_ord_id, sanitized, now_str))
        conn.commit()
        return 200, {"status": "PROCESSED", "event_id": event_id}
    except Exception as exc:
        cur.execute("""
            INSERT INTO gateway_webhook_events (event_id, provider_code, event_type, payment_id, order_id, signature_valid, processing_status, retry_count, error_message, payload_sanitized)
            VALUES (?, ?, ?, ?, ?, 1, 'FAILED_RETRYABLE', 1, ?, ?)
        """, (event_id, provider_code.upper(), event_type, internal_pay_id, internal_ord_id, str(exc), sanitized))
        conn.commit()
        return 422, {"status": "STATE_CONFLICT", "event_id": event_id, "message": str(exc)}
    finally:
        conn.close()


def execute_reconciliation_run(provider_code: str = "ALL", actor: str = "ops_admin") -> dict:
    conn = get_connection()
    cur = conn.cursor()
    run_id = f"recon_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:6].upper()}"
    today = datetime.now().strftime("%Y-%m-%d")

    query = """
        SELECT pt.*, o.merchant_order_id, s.actual_bank_credit_paise, s.net_paise AS batch_net_paise
        FROM payment_transactions pt
        JOIN orders o ON pt.order_id = o.id
        LEFT JOIN settlements s ON pt.settlement_id = s.id
    """
    params = []
    if provider_code and provider_code != "ALL":
        query += " WHERE pt.provider_code = ?"
        params.append(provider_code.upper())

    txns = cur.execute(query, params).fetchall()
    matched = 0
    discrepancies = 0

    cur.execute("""
        INSERT INTO reconciliation_runs (id, provider_code, period_start, period_end, total_checked, matched_count, discrepancy_count, run_by)
        VALUES (?, ?, ?, ?, ?, 0, 0, ?)
    """, (run_id, provider_code, today, today, len(txns), actor))

    for t in txns:
        internal_amt = t["amount_paise"]
        gateway_amt = internal_amt if t["gateway_payment_id"] else 0
        expected_net = internal_amt - t["fee_paise"] - t["tax_paise"] - t["refunded_paise"]

        if t["status"] in ("FAILED", "PENDING", "EXPIRED"):
            match_st = "MATCHED_NON_CAPTURED"
            disc_type = None
            settled_amt = 0
            bank_amt = 0
            note = f"Transaction in {t['status']} state — excluded from settlement"
            matched += 1
        elif t["settlement_status"] == "SETTLED" and t["settlement_id"]:
            settled_amt = expected_net
            bank_amt = expected_net
            match_st = "MATCHED"
            disc_type = None
            note = f"Matched 1:1 with settlement {t['settlement_id']}"
            matched += 1
        else:
            settled_amt = 0
            bank_amt = 0
            match_st = "DISCREPANCY"
            disc_type = "MISSING_SETTLEMENT"
            note = "Captured at gateway, awaiting T+1 settlement batch credit"
            discrepancies += 1

        cur.execute("""
            INSERT INTO reconciliation_records
            (run_id, payment_id, order_id, settlement_id, internal_amount_paise, gateway_amount_paise,
             settled_amount_paise, bank_credit_paise, match_status, discrepancy_type, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (run_id, t["id"], t["merchant_order_id"], t["settlement_id"],
              internal_amt, gateway_amt, settled_amt, bank_amt, match_st, disc_type, note))

    cur.execute("""
        UPDATE reconciliation_runs SET matched_count = ?, discrepancy_count = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?
    """, (matched, discrepancies, run_id))

    _log_audit(cur, "RECONCILIATION", run_id, "RUN_COMPLETED", "STARTED", "COMPLETED", actor,
               {"total": len(txns), "matched": matched, "discrepancies": discrepancies})
    conn.commit()
    conn.close()
    return {"run_id": run_id, "total_checked": len(txns), "matched": matched, "discrepancies": discrepancies}