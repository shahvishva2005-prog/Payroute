import json
from datetime import datetime, timedelta
from database import get_connection


def init_payment_ops_db():
    conn = get_connection()
    cur = conn.cursor()

    cur.executescript("""
    CREATE TABLE IF NOT EXISTS customers (
        id TEXT PRIMARY KEY,
        external_customer_id TEXT UNIQUE NOT NULL,
        full_name TEXT NOT NULL,
        email TEXT NOT NULL,
        mobile TEXT NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS merchants (
        id TEXT PRIMARY KEY,
        merchant_code TEXT UNIQUE NOT NULL,
        legal_name TEXT NOT NULL,
        trade_name TEXT NOT NULL,
        gstin TEXT,
        settlement_account_masked TEXT,
        settlement_ifsc TEXT,
        status TEXT DEFAULT 'ACTIVE',
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS payment_providers (
        id TEXT PRIMARY KEY,
        code TEXT UNIQUE NOT NULL,
        display_name TEXT NOT NULL,
        is_active INTEGER DEFAULT 1,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS payment_methods (
        id TEXT PRIMARY KEY,
        code TEXT UNIQUE NOT NULL,
        category TEXT NOT NULL,
        display_name TEXT NOT NULL,
        is_enabled INTEGER DEFAULT 1,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS orders (
        id TEXT PRIMARY KEY,
        merchant_order_id TEXT UNIQUE NOT NULL,
        merchant_id TEXT NOT NULL,
        customer_id TEXT NOT NULL,
        amount_paise INTEGER NOT NULL,
        currency TEXT NOT NULL DEFAULT 'INR',
        description TEXT,
        status TEXT NOT NULL DEFAULT 'CREATED',
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (merchant_id) REFERENCES merchants(id),
        FOREIGN KEY (customer_id) REFERENCES customers(id)
    );

    CREATE TABLE IF NOT EXISTS payment_transactions (
        id TEXT PRIMARY KEY,
        order_id TEXT NOT NULL,
        merchant_id TEXT NOT NULL,
        customer_id TEXT NOT NULL,
        provider_code TEXT NOT NULL,
        payment_method_code TEXT NOT NULL,
        upi_flow_type TEXT,
        bank_code TEXT,
        bank_name TEXT,
        amount_paise INTEGER NOT NULL,
        fee_paise INTEGER NOT NULL DEFAULT 0,
        tax_paise INTEGER NOT NULL DEFAULT 0,
        refunded_paise INTEGER NOT NULL DEFAULT 0,
        currency TEXT NOT NULL DEFAULT 'INR',
        status TEXT NOT NULL DEFAULT 'CREATED',
        gateway_order_id TEXT,
        gateway_payment_id TEXT UNIQUE,
        upi_rrn TEXT,
        upi_txn_id TEXT,
        payer_vpa_masked TEXT,
        payer_psp TEXT,
        bank_auth_status TEXT,
        bank_response_code TEXT,
        failure_reason TEXT,
        settlement_status TEXT NOT NULL DEFAULT 'UNSETTLED',
        settlement_id TEXT,
        is_simulated INTEGER NOT NULL DEFAULT 1,
        initiated_at DATETIME,
        completed_at DATETIME,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (order_id) REFERENCES orders(id),
        FOREIGN KEY (merchant_id) REFERENCES merchants(id),
        FOREIGN KEY (customer_id) REFERENCES customers(id)
    );

    CREATE TABLE IF NOT EXISTS payment_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        payment_id TEXT NOT NULL,
        attempt_number INTEGER NOT NULL DEFAULT 1,
        provider_code TEXT NOT NULL,
        payment_method_code TEXT NOT NULL,
        status TEXT NOT NULL,
        gateway_ref TEXT,
        error_description TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (payment_id) REFERENCES payment_transactions(id)
    );

    CREATE TABLE IF NOT EXISTS gateway_webhook_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id TEXT UNIQUE NOT NULL,
        provider_code TEXT NOT NULL,
        event_type TEXT NOT NULL,
        payment_id TEXT,
        order_id TEXT,
        signature_valid INTEGER NOT NULL DEFAULT 0,
        processing_status TEXT NOT NULL DEFAULT 'RECEIVED',
        retry_count INTEGER NOT NULL DEFAULT 0,
        error_message TEXT,
        payload_sanitized TEXT,
        received_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        processed_at DATETIME,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS idempotency_keys (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        merchant_id TEXT NOT NULL,
        idempotency_key TEXT NOT NULL,
        endpoint TEXT NOT NULL,
        request_hash TEXT NOT NULL,
        response_code INTEGER NOT NULL,
        response_body TEXT NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (merchant_id, idempotency_key, endpoint)
    );

    CREATE TABLE IF NOT EXISTS refunds (
        id TEXT PRIMARY KEY,
        payment_id TEXT NOT NULL,
        order_id TEXT NOT NULL,
        provider_code TEXT NOT NULL,
        gateway_refund_id TEXT UNIQUE,
        amount_paise INTEGER NOT NULL,
        currency TEXT NOT NULL DEFAULT 'INR',
        refund_type TEXT NOT NULL,
        reason TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'REQUESTED',
        initiated_by TEXT DEFAULT 'ops_admin',
        initiated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        completed_at DATETIME,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (payment_id) REFERENCES payment_transactions(id),
        FOREIGN KEY (order_id) REFERENCES orders(id)
    );

    CREATE TABLE IF NOT EXISTS refund_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        refund_id TEXT NOT NULL,
        from_status TEXT,
        to_status TEXT NOT NULL,
        note TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (refund_id) REFERENCES refunds(id)
    );

    CREATE TABLE IF NOT EXISTS settlements (
        id TEXT PRIMARY KEY,
        gateway_settlement_id TEXT UNIQUE NOT NULL,
        provider_code TEXT NOT NULL,
        settlement_date DATE NOT NULL,
        gross_paise INTEGER NOT NULL,
        refund_paise INTEGER NOT NULL DEFAULT 0,
        fee_paise INTEGER NOT NULL DEFAULT 0,
        tax_paise INTEGER NOT NULL DEFAULT 0,
        adjustment_paise INTEGER NOT NULL DEFAULT 0,
        net_paise INTEGER NOT NULL,
        actual_bank_credit_paise INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'PROCESSED',
        utr_number TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS settlement_transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        settlement_id TEXT NOT NULL,
        payment_id TEXT NOT NULL,
        gross_paise INTEGER NOT NULL,
        fee_paise INTEGER NOT NULL DEFAULT 0,
        tax_paise INTEGER NOT NULL DEFAULT 0,
        net_paise INTEGER NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (settlement_id) REFERENCES settlements(id),
        FOREIGN KEY (payment_id) REFERENCES payment_transactions(id)
    );

    CREATE TABLE IF NOT EXISTS reconciliation_runs (
        id TEXT PRIMARY KEY,
        provider_code TEXT NOT NULL,
        period_start DATE NOT NULL,
        period_end DATE NOT NULL,
        total_checked INTEGER NOT NULL DEFAULT 0,
        matched_count INTEGER NOT NULL DEFAULT 0,
        discrepancy_count INTEGER NOT NULL DEFAULT 0,
        run_by TEXT DEFAULT 'ops_admin',
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS reconciliation_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL,
        payment_id TEXT NOT NULL,
        order_id TEXT NOT NULL,
        settlement_id TEXT,
        internal_amount_paise INTEGER NOT NULL,
        gateway_amount_paise INTEGER NOT NULL,
        settled_amount_paise INTEGER NOT NULL,
        bank_credit_paise INTEGER NOT NULL,
        match_status TEXT NOT NULL,
        discrepancy_type TEXT,
        notes TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (run_id) REFERENCES reconciliation_runs(id)
    );

    CREATE TABLE IF NOT EXISTS transaction_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entry_ref TEXT UNIQUE NOT NULL,
        payment_id TEXT,
        refund_id TEXT,
        settlement_id TEXT,
        account_head TEXT NOT NULL,
        entry_type TEXT NOT NULL,
        amount_paise INTEGER NOT NULL,
        currency TEXT NOT NULL DEFAULT 'INR',
        narration TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS payment_audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entity_type TEXT NOT NULL,
        entity_id TEXT NOT NULL,
        action TEXT NOT NULL,
        from_state TEXT,
        to_state TEXT,
        actor TEXT DEFAULT 'system',
        metadata_json TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS gateway_configurations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider_code TEXT UNIQUE NOT NULL,
        environment_mode TEXT NOT NULL DEFAULT 'TEST',
        api_key_id_masked TEXT,
        api_secret_configured INTEGER NOT NULL DEFAULT 0,
        webhook_secret_configured INTEGER NOT NULL DEFAULT 0,
        merchant_account_ref TEXT,
        enabled_methods_json TEXT NOT NULL,
        is_primary INTEGER NOT NULL DEFAULT 0,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE INDEX IF NOT EXISTS idx_pay_txn_status ON payment_transactions(status);
    CREATE INDEX IF NOT EXISTS idx_pay_txn_method ON payment_transactions(payment_method_code);
    CREATE INDEX IF NOT EXISTS idx_pay_txn_created ON payment_transactions(created_at);
    CREATE INDEX IF NOT EXISTS idx_webhook_status ON gateway_webhook_events(processing_status);
    CREATE INDEX IF NOT EXISTS idx_refunds_payment ON refunds(payment_id);
    """)

    cur.execute("SELECT COUNT(*) FROM merchants")
    if cur.fetchone()[0] == 0:
        _seed_operational_data(cur)

    conn.commit()
    conn.close()


def _seed_operational_data(cur):
    cur.execute("""
        INSERT INTO merchants (id, merchant_code, legal_name, trade_name, gstin, settlement_account_masked, settlement_ifsc)
        VALUES ('merch_01', 'MID_892348', 'Acme Fintech Solutions Pvt Ltd', 'Acme Corp India', '24AABCA1234F1Z5', 'XXXXXX8120', 'PUNB0123400')
    """)

    customers = [
        ("cust_01", "CUST_1001", "Aarav Patel", "aarav.patel@example.in", "+91-98XXXXXX11"),
        ("cust_02", "CUST_1002", "Diya Sharma", "diya.sharma@example.in", "+91-98XXXXXX22"),
        ("cust_03", "CUST_1003", "Rohan Mehta", "rohan.mehta@example.in", "+91-98XXXXXX33"),
        ("cust_04", "CUST_1004", "Ananya Desai", "ananya.desai@example.in", "+91-98XXXXXX44"),
    ]
    cur.executemany(
        "INSERT INTO customers (id, external_customer_id, full_name, email, mobile) VALUES (?, ?, ?, ?, ?)",
        customers
    )

    cur.executemany(
        "INSERT INTO payment_providers (id, code, display_name) VALUES (?, ?, ?)",
        [
            ("prov_rzp", "RAZORPAY", "Razorpay Payment Aggregator"),
            ("prov_cf", "CASHFREE", "Cashfree Payments"),
        ]
    )

    cur.executemany(
        "INSERT INTO payment_methods (id, code, category, display_name) VALUES (?, ?, ?, ?)",
        [
            ("pm_upi_intent", "UPI_INTENT", "UPI", "UPI Intent (App Switch)"),
            ("pm_upi_qr", "UPI_QR", "UPI", "UPI Dynamic QR"),
            ("pm_nb", "NETBANKING", "NETBANKING", "Domestic Net Banking"),
        ]
    )

    cur.executemany("""
        INSERT INTO gateway_configurations
        (provider_code, environment_mode, api_key_id_masked, api_secret_configured, webhook_secret_configured, merchant_account_ref, enabled_methods_json, is_primary)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, [
        ("RAZORPAY", "TEST", "rzp_test_••••••98A1", 0, 0, "acc_RZP_ACME_01", json.dumps(["UPI_INTENT", "UPI_QR", "NETBANKING"]), 1),
        ("CASHFREE", "TEST", "CF_TEST_••••••44B2", 0, 0, "cf_merch_ACME_02", json.dumps(["UPI_INTENT", "UPI_QR", "NETBANKING"]), 0),
    ])

    now = datetime.now()
    sample_txns = [
        ("txn_1001", "ord_1001", "ORD-2026-1001", "cust_01", "RAZORPAY", "UPI_INTENT", "INTENT", None, None, 450000, 0, 0, 0, "CAPTURED", "order_rzp_1001", "pay_rzp_1001", "634219881001", "UPI634219881001", "aarav@okicici", "Google Pay (ICICI)", "VERIFIED", "00", None, "SETTLED", "setl_001", now - timedelta(days=2, hours=3)),
        ("txn_1002", "ord_1002", "ORD-2026-1002", "cust_02", "RAZORPAY", "UPI_QR", "DYNAMIC_QR", None, None, 125000, 0, 0, 0, "CAPTURED", "order_rzp_1002", "pay_rzp_1002", "634219881002", "UPI634219881002", "diya@ybl", "PhonePe (Yes Bank)", "VERIFIED", "00", None, "SETTLED", "setl_001", now - timedelta(days=2, hours=1)),
        ("txn_1003", "ord_1003", "ORD-2026-1003", "cust_03", "CASHFREE", "NETBANKING", None, "HDFC", "HDFC Bank", 1850000, 27750, 4995, 0, "CAPTURED", "cf_ord_1003", "cf_pay_1003", None, None, None, None, "AUTHENTICATED", "BANK_OK", None, "PENDING", None, now - timedelta(days=1, hours=4)),
        ("txn_1004", "ord_1004", "ORD-2026-1004", "cust_04", "RAZORPAY", "UPI_INTENT", "INTENT", None, None, 320000, 0, 0, 100000, "PARTIALLY_REFUNDED", "order_rzp_1004", "pay_rzp_1004", "634219881004", "UPI634219881004", "ananya@oksbi", "BHIM / SBI", "VERIFIED", "00", None, "SETTLED", "setl_001", now - timedelta(hours=18)),
        ("txn_1005", "ord_1005", "ORD-2026-1005", "cust_01", "RAZORPAY", "NETBANKING", None, "ICIC", "ICICI Bank", 950000, 14250, 2565, 0, "FAILED", "order_rzp_1005", "pay_rzp_1005", None, None, None, None, "FAILED", "U30", "Remitter bank authentication timed out", "UNSETTLED", None, now - timedelta(hours=6)),
        ("txn_1006", "ord_1006", "ORD-2026-1006", "cust_02", "CASHFREE", "UPI_QR", "DYNAMIC_QR", None, None, 75000, 0, 0, 0, "PENDING", "cf_ord_1006", "cf_pay_1006", None, "UPI634219881006", "diya@okaxis", "Paytm / Axis", "AWAITING_PIN", "09", None, "UNSETTLED", None, now - timedelta(minutes=25)),
    ]

    for t in sample_txns:
        (tid, oid, m_oid, cid, prov, pm, flow, bcode, bname, amt, fee, tax, ref_amt,
         status, g_oid, g_pid, rrn, upi_tid, vpa, psp, auth_st, resp_c, fail_r, setl_st, setl_id, ts) = t
        ts_str = ts.strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            INSERT INTO orders (id, merchant_order_id, merchant_id, customer_id, amount_paise, description, status, created_at, updated_at)
            VALUES (?, ?, 'merch_01', ?, ?, 'Domestic Checkout Order', ?, ?, ?)
        """, (oid, m_oid, cid, amt, "PAID" if status in ("CAPTURED", "PARTIALLY_REFUNDED") else status, ts_str, ts_str))

        cur.execute("""
            INSERT INTO payment_transactions
            (id, order_id, merchant_id, customer_id, provider_code, payment_method_code, upi_flow_type,
             bank_code, bank_name, amount_paise, fee_paise, tax_paise, refunded_paise, status,
             gateway_order_id, gateway_payment_id, upi_rrn, upi_txn_id, payer_vpa_masked, payer_psp,
             bank_auth_status, bank_response_code, failure_reason, settlement_status, settlement_id,
             is_simulated, initiated_at, completed_at, created_at, updated_at)
            VALUES (?, ?, 'merch_01', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
        """, (tid, oid, cid, prov, pm, flow, bcode, bname, amt, fee, tax, ref_amt, status,
              g_oid, g_pid, rrn, upi_tid, vpa, psp, auth_st, resp_c, fail_r, setl_st, setl_id,
              ts_str, ts_str if status in ("CAPTURED", "PARTIALLY_REFUNDED", "FAILED") else None, ts_str, ts_str))

        cur.execute("""
            INSERT INTO payment_audit_logs (entity_type, entity_id, action, from_state, to_state, actor, metadata_json, created_at)
            VALUES ('PAYMENT', ?, 'SEED_STATE', 'CREATED', ?, 'system', ?, ?)
        """, (tid, status, json.dumps({"provider": prov, "method": pm}), ts_str))

    cur.execute("""
        INSERT INTO refunds (id, payment_id, order_id, provider_code, gateway_refund_id, amount_paise, refund_type, reason, status, initiated_by, completed_at)
        VALUES ('rfnd_1001', 'txn_1004', 'ord_1004', 'RAZORPAY', 'rfnd_rzp_9001', 100000, 'PARTIAL', 'Customer returned 1 item', 'PROCESSED', 'ops_admin', ?)
    """, ((now - timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S"),))

    cur.execute("""
        INSERT INTO refund_events (refund_id, from_status, to_status, note)
        VALUES ('rfnd_1001', 'REQUESTED', 'PROCESSED', 'Refund settled via NPCI UPI reversal')
    """)

    cur.execute("""
        INSERT INTO settlements (id, gateway_settlement_id, provider_code, settlement_date, gross_paise, refund_paise, fee_paise, tax_paise, adjustment_paise, net_paise, actual_bank_credit_paise, status, utr_number)
        VALUES ('setl_001', 'setl_RZP_20261207', 'RAZORPAY', ?, 895000, 100000, 0, 0, 0, 795000, 795000, 'PROCESSED', 'PUNBH26341908211')
    """, ((now - timedelta(days=1)).strftime("%Y-%m-%d"),))

    cur.executemany("""
        INSERT INTO settlement_transactions (settlement_id, payment_id, gross_paise, fee_paise, tax_paise, net_paise)
        VALUES ('setl_001', ?, ?, 0, 0, ?)
    """, [
        ("txn_1001", 450000, 450000),
        ("txn_1002", 125000, 125000),
        ("txn_1004", 320000, 220000),
    ])

    cur.execute("""
        INSERT INTO gateway_webhook_events (event_id, provider_code, event_type, payment_id, order_id, signature_valid, processing_status, retry_count, payload_sanitized, processed_at)
        VALUES ('evt_rzp_881201', 'RAZORPAY', 'payment.captured', 'txn_1001', 'ord_1001', 1, 'PROCESSED', 0, '{"event":"payment.captured","payment_id":"pay_rzp_1001","amount_paise":450000}', ?)
    """, ((now - timedelta(days=2, hours=3)).strftime("%Y-%m-%d %H:%M:%S"),))