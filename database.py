import os
import sqlite3

DB_PATH = "/tmp/finguard_payments.db" if os.getenv("RENDER") else "finguard_payments.db"


def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn

def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("DROP TABLE IF EXISTS payment_nodes")
    cursor.execute("DROP TABLE IF EXISTS routing_edges")

    cursor.execute("""
        CREATE TABLE payment_nodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            node_name TEXT UNIQUE NOT NULL,
            display_label TEXT NOT NULL,
            code TEXT NOT NULL,
            zone TEXT DEFAULT 'DOMESTIC'
        )
    """)

    cursor.execute("""
        CREATE TABLE routing_edges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_node TEXT NOT NULL,
            target_node TEXT NOT NULL,
            payment_channel TEXT NOT NULL,
            cost_inr REAL NOT NULL,
            latency_ms REAL NOT NULL,
            corridor TEXT DEFAULT 'DOMESTIC'
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS transaction_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            corridor TEXT DEFAULT 'DOMESTIC',
            amount REAL NOT NULL,
            fraud_status TEXT NOT NULL,
            chosen_route TEXT,
            total_fee REAL,
            latency_ms REAL
        )
    """)

    seed_network(cursor)
    conn.commit()
    conn.close()


def seed_network(cursor):
    universal_nodes = [
        ("Customer", "Customer", "S", "COMMON"),
        ("Razorpay_Gateway", "Razorpay Hub", "RAZORPAY", "COMMON")
    ]

    domestic_nodes = [
        ("Kotak_Bank", "Kotak", "KOTAK", "DOMESTIC"),
        ("SBI_Bank", "SBI", "SBI", "DOMESTIC"),
        ("HDFC_Bank", "HDFC", "HDFC", "DOMESTIC"),
        ("ICICI_Bank", "ICICI", "ICICI", "DOMESTIC"),
        ("Axis_Bank", "Axis", "AXIS", "DOMESTIC"),
        ("PNB_Bank", "PNB", "PNB", "DOMESTIC"),
        ("Bank_of_Baroda", "BoB", "BOB", "DOMESTIC"),
        ("NPCI_Switch_Rail", "NPCI UPI Switch", "NPCI", "DOMESTIC"),
        ("Card_Switch_Rail", "RuPay Card Switch", "CARD", "DOMESTIC"),
        ("RBI_NEFT_Grid", "RBI NEFT / CBS Grid", "NEFT", "DOMESTIC"),
        ("Merchant", "Domestic Merchant", "R", "DOMESTIC")
    ]

    intl_nodes = [
        ("Kotak_Forex", "Kotak Forex Desk", "KOTAK", "INTERNATIONAL"),
        ("SBI_Forex", "SBI Foreign Desk", "SBI", "INTERNATIONAL"),
        ("HDFC_Forex", "HDFC Forex Desk", "HDFC", "INTERNATIONAL"),
        ("ICICI_Forex", "ICICI Global Desk", "ICICI", "INTERNATIONAL"),
        ("Axis_Forex", "Axis Forex Desk", "AXIS", "INTERNATIONAL"),
        ("PNB_Forex", "PNB Forex Desk", "PNB", "INTERNATIONAL"),
        ("Bank_of_Baroda_Forex", "BoB Forex Desk", "BOB", "INTERNATIONAL"),
        ("Visa_Network", "Visa Worldwide Rail", "VISA", "INTERNATIONAL"),
        ("Mastercard_Network", "Mastercard Global Rail", "MC", "INTERNATIONAL"),
        ("Amex_Network", "AmEx Direct Rail", "AMEX", "INTERNATIONAL"),
        ("JPMorgan_Correspondent", "J.P. Morgan NY", "JPM", "INTERNATIONAL"),
        ("Barclays_Correspondent", "Barclays London", "BARC", "INTERNATIONAL"),
        ("Intl_Merchant", "Global Merchant (US/EU)", "R_INTL", "INTERNATIONAL")
    ]

    cursor.executemany(
        "INSERT INTO payment_nodes (node_name, display_label, code, zone) VALUES (?, ?, ?, ?)",
        universal_nodes + domestic_nodes + intl_nodes
    )

    base_edges = [
        ("Customer", "Razorpay_Gateway", {"UPI": 0.10, "Card": 0.35, "Netbanking": 0.20}, 8.0),
        ("Razorpay_Gateway", "Kotak_Bank", {"UPI": 0.08, "Card": 0.25, "Netbanking": 0.15}, 8.0),
        ("Razorpay_Gateway", "Axis_Bank", {"UPI": 0.10, "Card": 0.28, "Netbanking": 0.18}, 9.0),
        ("Razorpay_Gateway", "SBI_Bank", {"UPI": 0.12, "Card": 0.30, "Netbanking": 0.20}, 10.0),
        ("Razorpay_Gateway", "HDFC_Bank", {"UPI": 0.09, "Card": 0.26, "Netbanking": 0.16}, 9.0),
        ("Razorpay_Gateway", "ICICI_Bank", {"UPI": 0.08, "Card": 0.24, "Netbanking": 0.15}, 8.0),
        ("Razorpay_Gateway", "PNB_Bank", {"UPI": 0.14, "Card": 0.32, "Netbanking": 0.22}, 11.0),
        ("Razorpay_Gateway", "Bank_of_Baroda", {"UPI": 0.13, "Card": 0.30, "Netbanking": 0.21}, 10.0),

        ("Kotak_Bank", "Axis_Bank", {"UPI": 0.04, "Card": 0.10, "Netbanking": 0.06}, 10.0),
        ("Axis_Bank", "Bank_of_Baroda", {"UPI": 0.04, "Card": 0.10, "Netbanking": 0.06}, 10.0),
        ("Bank_of_Baroda", "PNB_Bank", {"UPI": 0.04, "Card": 0.10, "Netbanking": 0.06}, 10.0),
        ("SBI_Bank", "HDFC_Bank", {"UPI": 0.04, "Card": 0.10, "Netbanking": 0.06}, 10.0),
        ("HDFC_Bank", "ICICI_Bank", {"UPI": 0.03, "Card": 0.08, "Netbanking": 0.05}, 8.0),
        ("Axis_Bank", "ICICI_Bank", {"UPI": 0.06, "Card": 0.14, "Netbanking": 0.09}, 9.0),

        ("Razorpay_Gateway", "NPCI_Switch_Rail", {"UPI": 0.15, "Card": 0.40, "Netbanking": 0.25}, 10.0),
        ("Kotak_Bank", "NPCI_Switch_Rail", {"UPI": 0.25, "Card": 0.50, "Netbanking": 0.30}, 8.0),
        ("Axis_Bank", "NPCI_Switch_Rail", {"UPI": 0.14, "Card": 0.35, "Netbanking": 0.22}, 8.0),
        ("Bank_of_Baroda", "NPCI_Switch_Rail", {"UPI": 0.18, "Card": 0.40, "Netbanking": 0.25}, 9.0),
        ("SBI_Bank", "NPCI_Switch_Rail", {"UPI": 0.16, "Card": 0.38, "Netbanking": 0.24}, 9.0),
        ("HDFC_Bank", "NPCI_Switch_Rail", {"UPI": 0.12, "Card": 0.32, "Netbanking": 0.20}, 7.0),
        ("ICICI_Bank", "NPCI_Switch_Rail", {"UPI": 0.13, "Card": 0.34, "Netbanking": 0.21}, 7.0),
        ("PNB_Bank", "NPCI_Switch_Rail", {"UPI": 0.16, "Card": 0.38, "Netbanking": 0.24}, 8.0),

        ("Razorpay_Gateway", "Card_Switch_Rail", {"UPI": 0.15, "Card": 0.38, "Netbanking": 0.25}, 10.0),
        ("Kotak_Bank", "Card_Switch_Rail", {"UPI": 0.25, "Card": 0.45, "Netbanking": 0.30}, 8.0),
        ("Axis_Bank", "Card_Switch_Rail", {"UPI": 0.14, "Card": 0.32, "Netbanking": 0.22}, 8.0),
        ("Bank_of_Baroda", "Card_Switch_Rail", {"UPI": 0.18, "Card": 0.36, "Netbanking": 0.25}, 9.0),
        ("SBI_Bank", "Card_Switch_Rail", {"UPI": 0.16, "Card": 0.35, "Netbanking": 0.24}, 9.0),
        ("HDFC_Bank", "Card_Switch_Rail", {"UPI": 0.12, "Card": 0.30, "Netbanking": 0.20}, 7.0),
        ("ICICI_Bank", "Card_Switch_Rail", {"UPI": 0.13, "Card": 0.31, "Netbanking": 0.21}, 7.0),
        ("PNB_Bank", "Card_Switch_Rail", {"UPI": 0.16, "Card": 0.35, "Netbanking": 0.24}, 8.0),

        ("Razorpay_Gateway", "RBI_NEFT_Grid", {"UPI": 0.15, "Card": 0.38, "Netbanking": 0.22}, 10.0),
        ("Kotak_Bank", "RBI_NEFT_Grid", {"UPI": 0.25, "Card": 0.45, "Netbanking": 0.28}, 9.0),
        ("Axis_Bank", "RBI_NEFT_Grid", {"UPI": 0.14, "Card": 0.32, "Netbanking": 0.19}, 8.0),
        ("Bank_of_Baroda", "RBI_NEFT_Grid", {"UPI": 0.18, "Card": 0.36, "Netbanking": 0.23}, 9.0),
        ("SBI_Bank", "RBI_NEFT_Grid", {"UPI": 0.16, "Card": 0.35, "Netbanking": 0.21}, 9.0),
        ("HDFC_Bank", "RBI_NEFT_Grid", {"UPI": 0.12, "Card": 0.30, "Netbanking": 0.17}, 7.0),
        ("ICICI_Bank", "RBI_NEFT_Grid", {"UPI": 0.13, "Card": 0.31, "Netbanking": 0.18}, 7.0),
        ("PNB_Bank", "RBI_NEFT_Grid", {"UPI": 0.16, "Card": 0.35, "Netbanking": 0.22}, 8.0),

        ("PNB_Bank", "Merchant", {"UPI": 0.08, "Card": 0.18, "Netbanking": 0.12}, 6.0),
        ("ICICI_Bank", "Merchant", {"UPI": 0.07, "Card": 0.16, "Netbanking": 0.10}, 5.0)
    ]

    all_rows = []
    for u, v, cost_dict, lat in base_edges:
        for channel in ["UPI", "Card", "Netbanking"]:
            c = cost_dict[channel]
            all_rows.append((u, v, channel, c, lat, "DOMESTIC"))
            all_rows.append((v, u, channel, c, lat, "DOMESTIC"))

    intl_edges = [
        ("Customer", "Razorpay_Gateway", {"Visa": 0.50, "Mastercard": 0.45, "Amex": 0.80}, 15.0),
        ("Razorpay_Gateway", "Kotak_Forex", {"Visa": 0.45, "Mastercard": 0.40, "Amex": 0.65}, 14.0),
        ("Razorpay_Gateway", "SBI_Forex", {"Visa": 0.60, "Mastercard": 0.55, "Amex": 0.80}, 18.0),
        ("Razorpay_Gateway", "HDFC_Forex", {"Visa": 0.40, "Mastercard": 0.35, "Amex": 0.60}, 12.0),
        ("Razorpay_Gateway", "ICICI_Forex", {"Visa": 0.38, "Mastercard": 0.32, "Amex": 0.55}, 11.0),
        ("Razorpay_Gateway", "Axis_Forex", {"Visa": 0.42, "Mastercard": 0.38, "Amex": 0.68}, 13.0),
        ("Razorpay_Gateway", "PNB_Forex", {"Visa": 0.65, "Mastercard": 0.60, "Amex": 0.90}, 19.0),
        ("Razorpay_Gateway", "Bank_of_Baroda_Forex", {"Visa": 0.55, "Mastercard": 0.50, "Amex": 0.75}, 16.0),

        ("Kotak_Forex", "Visa_Network", {"Visa": 0.68}, 32.0),
        ("SBI_Forex", "Visa_Network", {"Visa": 0.75}, 35.0),
        ("HDFC_Forex", "Visa_Network", {"Visa": 0.65}, 30.0),
        ("ICICI_Forex", "Visa_Network", {"Visa": 0.60}, 28.0),
        ("Axis_Forex", "Visa_Network", {"Visa": 0.66}, 31.0),
        ("PNB_Forex", "Visa_Network", {"Visa": 0.78}, 38.0),
        ("Bank_of_Baroda_Forex", "Visa_Network", {"Visa": 0.70}, 33.0),

        ("Kotak_Forex", "Mastercard_Network", {"Mastercard": 0.62}, 30.0),
        ("SBI_Forex", "Mastercard_Network", {"Mastercard": 0.70}, 32.0),
        ("HDFC_Forex", "Mastercard_Network", {"Mastercard": 0.55}, 28.0),
        ("ICICI_Forex", "Mastercard_Network", {"Mastercard": 0.50}, 26.0),
        ("Axis_Forex", "Mastercard_Network", {"Mastercard": 0.58}, 29.0),
        ("PNB_Forex", "Mastercard_Network", {"Mastercard": 0.72}, 35.0),
        ("Bank_of_Baroda_Forex", "Mastercard_Network", {"Mastercard": 0.60}, 31.0),

        ("Kotak_Forex", "Amex_Network", {"Amex": 1.15}, 26.0),
        ("SBI_Forex", "Amex_Network", {"Amex": 1.25}, 30.0),
        ("HDFC_Forex", "Amex_Network", {"Amex": 1.10}, 25.0),
        ("ICICI_Forex", "Amex_Network", {"Amex": 1.05}, 24.0),
        ("Axis_Forex", "Amex_Network", {"Amex": 1.20}, 28.0),
        ("PNB_Forex", "Amex_Network", {"Amex": 1.35}, 32.0),
        ("Bank_of_Baroda_Forex", "Amex_Network", {"Amex": 1.22}, 29.0),

        ("Visa_Network", "JPMorgan_Correspondent", {"Visa": 0.60}, 50.0),
        ("Visa_Network", "Barclays_Correspondent", {"Visa": 0.75}, 55.0),
        ("Mastercard_Network", "Barclays_Correspondent", {"Mastercard": 0.50}, 45.0),
        ("Mastercard_Network", "JPMorgan_Correspondent", {"Mastercard": 0.65}, 52.0),
        ("Amex_Network", "JPMorgan_Correspondent", {"Amex": 0.85}, 40.0),
        ("Amex_Network", "Barclays_Correspondent", {"Amex": 0.95}, 44.0),

        ("JPMorgan_Correspondent", "Intl_Merchant", {"Visa": 0.40, "Mastercard": 0.45, "Amex": 0.50}, 18.0),
        ("Barclays_Correspondent", "Intl_Merchant", {"Visa": 0.45, "Mastercard": 0.35, "Amex": 0.60}, 20.0),
        ("Razorpay_Gateway", "Intl_Merchant", {"Visa": 3.80, "Mastercard": 3.60, "Amex": 4.20}, 65.0)
    ]

    for u, v, cost_dict, lat in intl_edges:
        for channel, cost in cost_dict.items():
            all_rows.append((u, v, channel, cost, lat, "INTERNATIONAL"))
            all_rows.append((v, u, channel, cost, lat, "INTERNATIONAL"))

    cursor.executemany("""
        INSERT INTO routing_edges (source_node, target_node, payment_channel, cost_inr, latency_ms, corridor)
        VALUES (?, ?, ?, ?, ?, ?)
    """, all_rows)


def log_transaction(amount, fraud_status, chosen_route="N/A", total_fee=0.0, latency_ms=0.0, corridor="DOMESTIC"):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO transaction_logs (amount, fraud_status, chosen_route, total_fee, latency_ms, corridor)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (amount, fraud_status, chosen_route, total_fee, latency_ms, corridor))
    conn.commit()
    conn.close()


def get_recent_logs(limit=30):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM transaction_logs ORDER BY id DESC LIMIT ?", (limit,))
    logs = cursor.fetchall()
    conn.close()
    return logs


def delete_transaction_log(log_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM transaction_logs WHERE id = ?", (log_id,))
    conn.commit()
    conn.close()


def clear_all_transaction_logs():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM transaction_logs")
    cursor.execute("DELETE FROM sqlite_sequence WHERE name = 'transaction_logs'")
    conn.commit()
    conn.close()
