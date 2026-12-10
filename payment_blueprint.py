import io
import csv
import json
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, jsonify, Response, redirect, url_for
from database import get_connection
from payment_providers import SUPPORTED_NB_BANKS, get_provider_adapter
from payment_services import (
    create_order_and_initiate_payment,
    process_refund_request,
    ingest_gateway_webhook,
    execute_reconciliation_run,
    _log_audit
)

payment_bp = Blueprint("payment_ops", __name__)


def _date_clause(range_key: str, start_date: str = "", end_date: str = ""):
    now = datetime.now()
    if range_key == "today":
        return "date(pt.created_at) = date('now', 'localtime')", []
    if range_key == "yesterday":
        return "date(pt.created_at) = date('now', 'localtime', '-1 day')", []
    if range_key == "7d":
        return "pt.created_at >= ?", [(now - timedelta(days=7)).strftime("%Y-%m-%d 00:00:00")]
    if range_key == "30d":
        return "pt.created_at >= ?", [(now - timedelta(days=30)).strftime("%Y-%m-%d 00:00:00")]
    if range_key == "custom" and start_date and end_date:
        return "date(pt.created_at) BETWEEN ? AND ?", [start_date, end_date]
    return "1=1", []


@payment_bp.route("/api/payments/orders", methods=["POST"])
def api_create_order():
    data = request.get_json(silent=True) or request.form.to_dict()
    adapter = get_provider_adapter(data.get("provider_code"))
    amount_paise = int(round(float(data.get("amount_inr", 0)) * 100))
    if amount_paise <= 0:
        return jsonify({"status": "ERROR", "message": "Invalid amount"}), 400
    res = adapter.createOrder({"amount_paise": amount_paise, "merchant_order_id": data.get("order_id", "ORD_API")})
    return jsonify({"status": "SUCCESS", **res}), 201


@payment_bp.route("/api/payments/initiate", methods=["POST"])
def api_initiate_payment():
    data = request.get_json(silent=True) or request.form.to_dict()
    idem_key = request.headers.get("Idempotency-Key") or data.get("idempotency_key")
    code, body = create_order_and_initiate_payment(data, idempotency_key=idem_key)
    return jsonify(body), code


@payment_bp.route("/api/payments", methods=["GET"])
def api_list_payments():
    conn = get_connection()
    rows = conn.execute("""
        SELECT pt.*, o.merchant_order_id, c.full_name AS customer_name, c.email
        FROM payment_transactions pt
        JOIN orders o ON pt.order_id = o.id
        JOIN customers c ON pt.customer_id = c.id
        ORDER BY pt.created_at DESC LIMIT 100
    """).fetchall()
    conn.close()
    return jsonify({"status": "SUCCESS", "count": len(rows), "data": [dict(r) for r in rows]})


@payment_bp.route("/api/payments/<payment_id>", methods=["GET"])
def api_get_payment(payment_id):
    conn = get_connection()
    row = conn.execute("""
        SELECT pt.*, o.merchant_order_id, o.description, c.full_name AS customer_name, c.email, c.mobile
        FROM payment_transactions pt
        JOIN orders o ON pt.order_id = o.id
        JOIN customers c ON pt.customer_id = c.id
        WHERE pt.id = ?
    """, (payment_id,)).fetchone()
    audits = conn.execute("SELECT * FROM payment_audit_logs WHERE entity_id = ? ORDER BY id ASC", (payment_id,)).fetchall()
    conn.close()
    if not row:
        return jsonify({"status": "ERROR", "message": "Payment not found"}), 404
    return jsonify({"status": "SUCCESS", "payment": dict(row), "events": [dict(a) for a in audits]})


@payment_bp.route("/api/payments/<payment_id>/status", methods=["GET"])
def api_verify_payment_status(payment_id):
    conn = get_connection()
    row = conn.execute("SELECT * FROM payment_transactions WHERE id = ?", (payment_id,)).fetchone()
    conn.close()
    if not row:
        return jsonify({"status": "ERROR", "message": "Payment not found"}), 404
    adapter = get_provider_adapter(row["provider_code"])
    gw_status = adapter.fetchPaymentStatus(row["gateway_payment_id"] or payment_id)
    return jsonify({"status": "SUCCESS", "internal_status": row["status"], "gateway_verification": gw_status})


@payment_bp.route("/api/refunds", methods=["GET", "POST"])
def api_refunds():
    if request.method == "POST":
        data = request.get_json(silent=True) or request.form.to_dict()
        idem_key = request.headers.get("Idempotency-Key") or data.get("idempotency_key")
        code, body = process_refund_request(data, idempotency_key=idem_key)
        return jsonify(body), code

    conn = get_connection()
    rows = conn.execute("SELECT * FROM refunds ORDER BY initiated_at DESC").fetchall()
    conn.close()
    return jsonify({"status": "SUCCESS", "data": [dict(r) for r in rows]})


@payment_bp.route("/api/refunds/<refund_id>", methods=["GET"])
def api_get_refund(refund_id):
    conn = get_connection()
    row = conn.execute("SELECT * FROM refunds WHERE id = ?", (refund_id,)).fetchone()
    events = conn.execute("SELECT * FROM refund_events WHERE refund_id = ? ORDER BY id ASC", (refund_id,)).fetchall()
    conn.close()
    if not row:
        return jsonify({"status": "ERROR", "message": "Refund not found"}), 404
    return jsonify({"status": "SUCCESS", "refund": dict(row), "events": [dict(e) for e in events]})


@payment_bp.route("/api/webhooks/<provider>", methods=["POST"])
def api_webhook(provider):
    raw_body = request.get_data()
    sig = request.headers.get("X-Razorpay-Signature") or request.headers.get("x-webhook-signature") or ""
    ts = request.headers.get("x-webhook-timestamp") or ""
    bypass = request.args.get("simulate") == "1"
    code, body = ingest_gateway_webhook(provider.upper(), raw_body, sig, ts, bypass_sig_for_demo=bypass)
    return jsonify(body), code


@payment_bp.route("/api/settlements", methods=["GET"])
def api_settlements():
    conn = get_connection()
    rows = conn.execute("SELECT * FROM settlements ORDER BY settlement_date DESC").fetchall()
    conn.close()
    return jsonify({"status": "SUCCESS", "data": [dict(r) for r in rows]})


@payment_bp.route("/api/settlements/<settlement_id>", methods=["GET"])
def api_settlement_detail(settlement_id):
    conn = get_connection()
    s = conn.execute("SELECT * FROM settlements WHERE id = ?", (settlement_id,)).fetchone()
    txns = conn.execute("SELECT * FROM settlement_transactions WHERE settlement_id = ?", (settlement_id,)).fetchall()
    conn.close()
    if not s:
        return jsonify({"status": "ERROR", "message": "Settlement not found"}), 404
    return jsonify({"status": "SUCCESS", "settlement": dict(s), "transactions": [dict(t) for t in txns]})


@payment_bp.route("/api/reconciliation/run", methods=["POST"])
def api_run_reconciliation():
    data = request.get_json(silent=True) or request.form.to_dict()
    res = execute_reconciliation_run(data.get("provider_code", "ALL"))
    return jsonify({"status": "SUCCESS", **res})


@payment_bp.route("/api/reconciliation", methods=["GET"])
def api_list_reconciliation():
    conn = get_connection()
    runs = conn.execute("SELECT * FROM reconciliation_runs ORDER BY created_at DESC").fetchall()
    conn.close()
    return jsonify({"status": "SUCCESS", "data": [dict(r) for r in runs]})


@payment_bp.route("/api/reconciliation/<run_id>", methods=["GET"])
def api_get_reconciliation(run_id):
    conn = get_connection()
    run = conn.execute("SELECT * FROM reconciliation_runs WHERE id = ?", (run_id,)).fetchone()
    recs = conn.execute("SELECT * FROM reconciliation_records WHERE run_id = ?", (run_id,)).fetchall()
    conn.close()
    if not run:
        return jsonify({"status": "ERROR", "message": "Run not found"}), 404
    return jsonify({"status": "SUCCESS", "run": dict(run), "records": [dict(r) for r in recs]})


@payment_bp.route("/api/admin/gateway-config", methods=["GET", "PUT", "POST"])
def api_gateway_config():
    conn = get_connection()
    cur = conn.cursor()
    if request.method in ("PUT", "POST"):
        data = request.get_json(silent=True) or request.form.to_dict()
        provider = data.get("provider_code", "RAZORPAY").upper()
        env_mode = data.get("environment_mode", "TEST").upper()
        key_id = (data.get("api_key_id") or "").strip()
        masked_key = f"{key_id[:8]}••••••{key_id[-4:]}" if len(key_id) >= 12 else "••••••CONFIGURED"
        has_secret = 1 if data.get("api_secret") else 0
        has_wh_secret = 1 if data.get("webhook_secret") else 0
        merch_ref = (data.get("merchant_account_ref") or "").strip()
        methods = data.get("enabled_methods") or ["UPI_INTENT", "UPI_QR", "NETBANKING"]
        if isinstance(methods, str):
            methods = [m.strip() for m in methods.split(",") if m.strip()]
        is_primary = 1 if str(data.get("is_primary", "1")) in ("1", "true", "on") else 0

        if is_primary:
            cur.execute("UPDATE gateway_configurations SET is_primary = 0")

        cur.execute("""
            UPDATE gateway_configurations
            SET environment_mode = ?, api_key_id_masked = ?,
                api_secret_configured = CASE WHEN ? = 1 THEN 1 ELSE api_secret_configured END,
                webhook_secret_configured = CASE WHEN ? = 1 THEN 1 ELSE webhook_secret_configured END,
                merchant_account_ref = ?, enabled_methods_json = ?, is_primary = ?, updated_at = CURRENT_TIMESTAMP
            WHERE provider_code = ?
        """, (env_mode, masked_key, has_secret, has_wh_secret, merch_ref, json.dumps(methods), is_primary, provider))

        _log_audit(cur, "GATEWAY_CONFIG", provider, "CONFIG_UPDATED", None, env_mode, "ops_admin",
                   {"merchant_ref": merch_ref, "is_primary": is_primary})
        conn.commit()
        conn.close()
        if request.form:
            return redirect(url_for("payment_ops.ops_config", saved=1))
        return jsonify({"status": "SUCCESS", "provider": provider})

    rows = cur.execute("SELECT * FROM gateway_configurations").fetchall()
    conn.close()
    return jsonify({"status": "SUCCESS", "data": [dict(r) for r in rows]})


@payment_bp.route("/api/reports/<report_type>", methods=["GET"])
def api_export_report(report_type):
    fmt = request.args.get("format", "csv").lower()
    conn = get_connection()
    if report_type == "refunds":
        rows = conn.execute("SELECT * FROM refunds ORDER BY initiated_at DESC").fetchall()
    elif report_type == "settlements":
        rows = conn.execute("SELECT * FROM settlements ORDER BY settlement_date DESC").fetchall()
    elif report_type == "upi":
        rows = conn.execute("SELECT * FROM payment_transactions WHERE payment_method_code LIKE 'UPI%' ORDER BY created_at DESC").fetchall()
    elif report_type == "netbanking":
        rows = conn.execute("SELECT * FROM payment_transactions WHERE payment_method_code = 'NETBANKING' ORDER BY created_at DESC").fetchall()
    elif report_type == "failed":
        rows = conn.execute("SELECT * FROM payment_transactions WHERE status = 'FAILED' ORDER BY created_at DESC").fetchall()
    elif report_type == "reconciliation":
        rows = conn.execute("SELECT * FROM reconciliation_records ORDER BY id DESC").fetchall()
    else:
        rows = conn.execute("""
            SELECT pt.id, o.merchant_order_id, c.full_name, pt.provider_code, pt.payment_method_code,
                   pt.bank_name, pt.amount_paise/100.0 AS amount_inr, pt.fee_paise/100.0 AS fee_inr,
                   pt.status, pt.settlement_status, pt.gateway_payment_id, pt.upi_rrn, pt.created_at
            FROM payment_transactions pt
            JOIN orders o ON pt.order_id = o.id
            JOIN customers c ON pt.customer_id = c.id
            ORDER BY pt.created_at DESC
        """).fetchall()
    conn.close()

    dict_rows = [dict(r) for r in rows]
    if fmt == "json":
        return jsonify({"status": "SUCCESS", "report": report_type, "data": dict_rows})

    output = io.StringIO()
    if dict_rows:
        writer = csv.DictWriter(output, fieldnames=list(dict_rows[0].keys()))
        writer.writeheader()
        writer.writerows(dict_rows)
    else:
        output.write("No records found\n")

    ext = "xls" if fmt == "excel" else "csv"
    mime = "application/vnd.ms-excel" if fmt == "excel" else "text/csv"
    return Response(
        output.getvalue(),
        mimetype=mime,
        headers={"Content-Disposition": f"attachment; filename=payroute_{report_type}_report.{ext}"}
    )


@payment_bp.route("/ops/overview")
def ops_overview():
    range_key = request.args.get("range", "all")
    start_date = request.args.get("start", "")
    end_date = request.args.get("end", "")
    where_sql, params = _date_clause(range_key, start_date, end_date)

    conn = get_connection()
    txns = conn.execute(f"""
        SELECT pt.*, o.merchant_order_id, c.full_name AS customer_name
        FROM payment_transactions pt
        JOIN orders o ON pt.order_id = o.id
        JOIN customers c ON pt.customer_id = c.id
        WHERE {where_sql}
        ORDER BY pt.created_at DESC
    """, params).fetchall()

    today_vol = conn.execute("""
        SELECT COALESCE(SUM(amount_paise), 0) AS v FROM payment_transactions
        WHERE date(created_at) = date('now', 'localtime') AND status IN ('CAPTURED', 'PARTIALLY_REFUNDED')
    """).fetchone()["v"]

    daily_rows = conn.execute("""
        SELECT date(created_at) AS d,
               SUM(CASE WHEN status IN ('CAPTURED', 'PARTIALLY_REFUNDED') THEN amount_paise ELSE 0 END)/100.0 AS captured_inr,
               COUNT(*) AS total_cnt,
               SUM(CASE WHEN status IN ('CAPTURED', 'PARTIALLY_REFUNDED') THEN 1 ELSE 0 END) AS ok_cnt
        FROM payment_transactions
        GROUP BY date(created_at) ORDER BY d ASC LIMIT 14
    """).fetchall()

    monthly_rows = conn.execute("""
        SELECT strftime('%Y-%m', created_at) AS m,
               SUM(CASE WHEN status IN ('CAPTURED', 'PARTIALLY_REFUNDED') THEN amount_paise ELSE 0 END)/100.0 AS vol_inr
        FROM payment_transactions
        GROUP BY strftime('%Y-%m', created_at) ORDER BY m ASC LIMIT 12
    """).fetchall()
    conn.close()

    total_vol = sum(t["amount_paise"] for t in txns)
    captured_txns = [t for t in txns if t["status"] in ("CAPTURED", "PARTIALLY_REFUNDED", "REFUNDED")]
    failed_txns = [t for t in txns if t["status"] == "FAILED"]
    pending_txns = [t for t in txns if t["status"] in ("PENDING", "INITIATED", "AUTHORIZED")]
    total_refunds = sum(t["refunded_paise"] for t in txns)
    captured_gross = sum(t["amount_paise"] for t in captured_txns)
    net_vol = captured_gross - total_refunds
    avg_val = (captured_gross // len(captured_txns)) if captured_txns else 0
    setl_pending = sum(t["amount_paise"] - t["fee_paise"] - t["tax_paise"] - t["refunded_paise"]
                       for t in captured_txns if t["settlement_status"] != "SETTLED")

    upi_count = sum(1 for t in txns if t["payment_method_code"].startswith("UPI"))
    nb_count = sum(1 for t in txns if t["payment_method_code"] == "NETBANKING")

    metrics = {
        "total_vol_inr": total_vol / 100.0,
        "success_count": len(captured_txns),
        "failed_count": len(failed_txns),
        "pending_count": len(pending_txns),
        "total_refunds_inr": total_refunds / 100.0,
        "net_vol_inr": net_vol / 100.0,
        "avg_val_inr": avg_val / 100.0,
        "setl_pending_inr": setl_pending / 100.0,
        "today_vol_inr": today_vol / 100.0,
        "upi_count": upi_count,
        "nb_count": nb_count,
    }

    chart_data = {
        "daily_labels": [r["d"] for r in daily_rows],
        "daily_volumes": [r["captured_inr"] for r in daily_rows],
        "daily_sr": [round((r["ok_cnt"] / r["total_cnt"]) * 100, 1) if r["total_cnt"] else 0 for r in daily_rows],
        "monthly_labels": [r["m"] for r in monthly_rows],
        "monthly_volumes": [r["vol_inr"] for r in monthly_rows],
    }

    return render_template(
        "ops/overview.html",
        metrics=metrics,
        recent_txns=txns[:10],
        failed_alerts=failed_txns[:5],
        chart_data=chart_data,
        range_key=range_key,
        start_date=start_date,
        end_date=end_date
    )


@payment_bp.route("/ops/checkout")
def ops_checkout():
    conn = get_connection()
    cfg = conn.execute("SELECT * FROM gateway_configurations WHERE is_primary = 1 LIMIT 1").fetchone()
    conn.close()
    return render_template("ops/checkout_domestic.html", banks=SUPPORTED_NB_BANKS, active_config=cfg)


@payment_bp.route("/ops/transactions")
def ops_transactions():
    q = (request.args.get("q") or "").strip()
    method = request.args.get("method", "")
    status = request.args.get("status", "")
    gateway = request.args.get("gateway", "")
    date_filter = request.args.get("date", "")

    sql = """
        SELECT pt.*, o.merchant_order_id, o.description, c.full_name AS customer_name, c.email, c.mobile
        FROM payment_transactions pt
        JOIN orders o ON pt.order_id = o.id
        JOIN customers c ON pt.customer_id = c.id
        WHERE 1=1
    """
    params = []
    if q:
        sql += " AND (pt.id LIKE ? OR o.merchant_order_id LIKE ? OR c.full_name LIKE ? OR pt.gateway_payment_id LIKE ?)"
        like_q = f"%{q}%"
        params.extend([like_q, like_q, like_q, like_q])
    if method:
        sql += " AND pt.payment_method_code = ?"
        params.append(method)
    if status:
        sql += " AND pt.status = ?"
        params.append(status)
    if gateway:
        sql += " AND pt.provider_code = ?"
        params.append(gateway)
    if date_filter:
        sql += " AND date(pt.created_at) = ?"
        params.append(date_filter)

    sql += " ORDER BY pt.created_at DESC"
    conn = get_connection()
    txns = conn.execute(sql, params).fetchall()
    conn.close()
    return render_template("ops/transactions.html", txns=txns, filters={"q": q, "method": method, "status": status, "gateway": gateway, "date": date_filter})


@payment_bp.route("/ops/upi")
def ops_upi():
    conn = get_connection()
    txns = conn.execute("""
        SELECT pt.*, o.merchant_order_id, c.full_name AS customer_name
        FROM payment_transactions pt
        JOIN orders o ON pt.order_id = o.id
        JOIN customers c ON pt.customer_id = c.id
        WHERE pt.payment_method_code IN ('UPI_INTENT', 'UPI_QR')
        ORDER BY pt.created_at DESC
    """).fetchall()
    conn.close()
    intent_cnt = sum(1 for t in txns if t["payment_method_code"] == "UPI_INTENT")
    qr_cnt = sum(1 for t in txns if t["payment_method_code"] == "UPI_QR")
    ok_cnt = sum(1 for t in txns if t["status"] in ("CAPTURED", "PARTIALLY_REFUNDED", "REFUNDED"))
    return render_template("ops/upi_management.html", txns=txns, stats={"total": len(txns), "intent": intent_cnt, "qr": qr_cnt, "captured": ok_cnt})


@payment_bp.route("/ops/netbanking")
def ops_netbanking():
    conn = get_connection()
    txns = conn.execute("""
        SELECT pt.*, o.merchant_order_id, c.full_name AS customer_name, c.email
        FROM payment_transactions pt
        JOIN orders o ON pt.order_id = o.id
        JOIN customers c ON pt.customer_id = c.id
        WHERE pt.payment_method_code = 'NETBANKING'
        ORDER BY pt.created_at DESC
    """).fetchall()
    bank_summary = conn.execute("""
        SELECT COALESCE(bank_name, 'Other Bank') AS bank_name,
               COUNT(*) AS total_txns,
               SUM(CASE WHEN status IN ('CAPTURED', 'PARTIALLY_REFUNDED') THEN 1 ELSE 0 END) AS ok_txns,
               SUM(CASE WHEN status = 'FAILED' THEN 1 ELSE 0 END) AS fail_txns,
               SUM(amount_paise)/100.0 AS vol_inr
        FROM payment_transactions
        WHERE payment_method_code = 'NETBANKING'
        GROUP BY bank_name
    """).fetchall()
    conn.close()
    return render_template("ops/netbanking_management.html", txns=txns, bank_summary=bank_summary)


@payment_bp.route("/ops/refunds")
def ops_refunds():
    conn = get_connection()
    refundable = conn.execute("""
        SELECT pt.*, o.merchant_order_id, c.full_name AS customer_name
        FROM payment_transactions pt
        JOIN orders o ON pt.order_id = o.id
        JOIN customers c ON pt.customer_id = c.id
        WHERE pt.status IN ('CAPTURED', 'PARTIALLY_REFUNDED') AND (pt.amount_paise - pt.refunded_paise) > 0
        ORDER BY pt.created_at DESC
    """).fetchall()
    refunds = conn.execute("""
        SELECT r.*, o.merchant_order_id
        FROM refunds r
        JOIN orders o ON r.order_id = o.id
        ORDER BY r.initiated_at DESC
    """).fetchall()
    conn.close()
    return render_template("ops/refunds.html", refundable=refundable, refunds=refunds)


@payment_bp.route("/ops/webhooks")
def ops_webhooks():
    conn = get_connection()
    events = conn.execute("SELECT * FROM gateway_webhook_events ORDER BY received_at DESC LIMIT 100").fetchall()
    conn.close()
    return render_template("ops/webhooks.html", events=events)


@payment_bp.route("/ops/settlements")
def ops_settlements():
    conn = get_connection()
    settlements = conn.execute("SELECT * FROM settlements ORDER BY settlement_date DESC").fetchall()
    runs = conn.execute("SELECT * FROM reconciliation_runs ORDER BY created_at DESC LIMIT 10").fetchall()
    latest_records = []
    if runs:
        latest_records = conn.execute("SELECT * FROM reconciliation_records WHERE run_id = ?", (runs[0]["id"],)).fetchall()
    conn.close()
    return render_template("ops/settlements.html", settlements=settlements, runs=runs, records=latest_records)


@payment_bp.route("/ops/config")
def ops_config():
    conn = get_connection()
    configs = conn.execute("SELECT * FROM gateway_configurations").fetchall()
    audits = conn.execute("SELECT * FROM payment_audit_logs WHERE entity_type = 'GATEWAY_CONFIG' ORDER BY id DESC LIMIT 15").fetchall()
    conn.close()
    return render_template("ops/gateway_config.html", configs=configs, audits=audits, saved=request.args.get("saved"))


@payment_bp.route("/ops/reports")
def ops_reports():
    conn = get_connection()
    gw_perf = conn.execute("""
        SELECT provider_code, COUNT(*) AS total,
               SUM(CASE WHEN status IN ('CAPTURED', 'PARTIALLY_REFUNDED') THEN 1 ELSE 0 END) AS captured,
               SUM(amount_paise)/100.0 AS vol_inr
        FROM payment_transactions GROUP BY provider_code
    """).fetchall()
    bank_perf = conn.execute("""
        SELECT COALESCE(bank_name, 'UPI PSP Network') AS rail_entity, COUNT(*) AS total,
               SUM(CASE WHEN status IN ('CAPTURED', 'PARTIALLY_REFUNDED') THEN 1 ELSE 0 END) AS captured,
               SUM(amount_paise)/100.0 AS vol_inr
        FROM payment_transactions GROUP BY rail_entity
    """).fetchall()
    conn.close()
    return render_template("ops/reports.html", gw_perf=gw_perf, bank_perf=bank_perf)


@payment_bp.route("/ops/compliance")
def ops_compliance():
    return render_template("ops/compliance.html")