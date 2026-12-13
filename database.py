import os
import sqlite3
from datetime import datetime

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

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS routing_edges (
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
            timestamp TEXT NOT NULL,
            amount REAL NOT NULL,
            fraud_status TEXT NOT NULL,
            chosen_route TEXT NOT NULL,
            total_fee REAL NOT NULL,
            latency_ms REAL NOT NULL,
            corridor TEXT DEFAULT 'DOMESTIC'
        )
    """)

    cursor.execute("SELECT COUNT(*) FROM routing_edges")
    if cursor.fetchone()[0] == 0:
        edges = [
            # UPI Corridor
            ("Customer", "Razorpay_Gateway", "UPI", 0.05, 5.0, "DOMESTIC"),
            ("Kotak_Bank", "Razorpay_Gateway", "UPI", 0.12, 8.0, "DOMESTIC"),
            ("Axis_Bank", "Razorpay_Gateway", "UPI", 0.15, 9.0, "DOMESTIC"),
            ("Bank_of_Baroda", "Razorpay_Gateway", "UPI", 0.18, 11.0, "DOMESTIC"),
            ("SBI_Bank", "Razorpay_Gateway", "UPI", 0.10, 7.0, "DOMESTIC"),
            ("HDFC_Bank", "Razorpay_Gateway", "UPI", 0.11, 6.5, "DOMESTIC"),
            ("ICICI_Bank", "Razorpay_Gateway", "UPI", 0.13, 7.5, "DOMESTIC"),
            ("PNB_Bank", "Razorpay_Gateway", "UPI", 0.16, 10.0, "DOMESTIC"),
            ("Kotak_Bank", "Axis_Bank", "UPI", 0.08, 6.0, "DOMESTIC"),
            ("Axis_Bank", "Bank_of_Baroda", "UPI", 0.09, 6.5, "DOMESTIC"),
            ("Bank_of_Baroda", "PNB_Bank", "UPI", 0.07, 5.5, "DOMESTIC"),
            ("SBI_Bank", "HDFC_Bank", "UPI", 0.06, 5.0, "DOMESTIC"),
            ("HDFC_Bank", "ICICI_Bank", "UPI", 0.07, 5.5, "DOMESTIC"),
            ("Axis_Bank", "ICICI_Bank", "UPI", 0.14, 8.5, "DOMESTIC"),
            ("Razorpay_Gateway", "NPCI_Switch_Rail", "UPI", 0.10, 6.0, "DOMESTIC"),
            ("Kotak_Bank", "NPCI_Switch_Rail", "UPI", 0.35, 14.0, "DOMESTIC"),
            ("Axis_Bank", "NPCI_Switch_Rail", "UPI", 0.22, 11.0, "DOMESTIC"),
            ("Bank_of_Baroda", "NPCI_Switch_Rail", "UPI", 0.25, 12.0, "DOMESTIC"),
            ("PNB_Bank", "NPCI_Switch_Rail", "UPI", 0.18, 9.5, "DOMESTIC"),
            ("SBI_Bank", "NPCI_Switch_Rail", "UPI", 0.15, 8.5, "DOMESTIC"),
            ("HDFC_Bank", "NPCI_Switch_Rail", "UPI", 0.16, 8.0, "DOMESTIC"),
            ("ICICI_Bank", "NPCI_Switch_Rail", "UPI", 0.19, 9.0, "DOMESTIC"),
            ("NPCI_Switch_Rail", "PNB_Bank", "UPI", 0.12, 7.0, "DOMESTIC"),
            ("NPCI_Switch_Rail", "ICICI_Bank", "UPI", 0.14, 7.5, "DOMESTIC"),
            ("NPCI_Switch_Rail", "HDFC_Bank", "UPI", 0.13, 7.0, "DOMESTIC"),
            ("NPCI_Switch_Rail", "SBI_Bank", "UPI", 0.12, 6.8, "DOMESTIC"),
            ("NPCI_Switch_Rail", "Axis_Bank", "UPI", 0.15, 8.0, "DOMESTIC"),
            ("NPCI_Switch_Rail", "Kotak_Bank", "UPI", 0.16, 8.5, "DOMESTIC"),
            ("NPCI_Switch_Rail", "Bank_of_Baroda", "UPI", 0.17, 9.0, "DOMESTIC"),
            ("PNB_Bank", "Merchant", "UPI", 0.08, 5.0, "DOMESTIC"),
            ("ICICI_Bank", "Merchant", "UPI", 0.09, 5.5, "DOMESTIC"),
            ("HDFC_Bank", "Merchant", "UPI", 0.08, 5.0, "DOMESTIC"),
            ("SBI_Bank", "Merchant", "UPI", 0.07, 4.8, "DOMESTIC"),
            ("Axis_Bank", "Merchant", "UPI", 0.10, 6.0, "DOMESTIC"),
            ("Kotak_Bank", "Merchant", "UPI", 0.11, 6.5, "DOMESTIC"),
            ("Bank_of_Baroda", "Merchant", "UPI", 0.12, 7.0, "DOMESTIC"),

            # RuPay Debit Card Corridor
            ("Customer", "Razorpay_Gateway", "Card", 0.15, 10.0, "DOMESTIC"),
            ("Kotak_Bank", "Razorpay_Gateway", "Card", 0.25, 12.0, "DOMESTIC"),
            ("Axis_Bank", "Razorpay_Gateway", "Card", 0.28, 13.0, "DOMESTIC"),
            ("Bank_of_Baroda", "Razorpay_Gateway", "Card", 0.30, 15.0, "DOMESTIC"),
            ("SBI_Bank", "Razorpay_Gateway", "Card", 0.22, 11.0, "DOMESTIC"),
            ("HDFC_Bank", "Razorpay_Gateway", "Card", 0.24, 11.5, "DOMESTIC"),
            ("ICICI_Bank", "Razorpay_Gateway", "Card", 0.26, 12.5, "DOMESTIC"),
            ("PNB_Bank", "Razorpay_Gateway", "Card", 0.29, 14.0, "DOMESTIC"),
            ("Kotak_Bank", "Axis_Bank", "Card", 0.14, 9.0, "DOMESTIC"),
            ("Axis_Bank", "Bank_of_Baroda", "Card", 0.15, 9.5, "DOMESTIC"),
            ("Bank_of_Baroda", "PNB_Bank", "Card", 0.13, 8.5, "DOMESTIC"),
            ("SBI_Bank", "HDFC_Bank", "Card", 0.12, 8.0, "DOMESTIC"),
            ("HDFC_Bank", "ICICI_Bank", "Card", 0.14, 8.5, "DOMESTIC"),
            ("Axis_Bank", "ICICI_Bank", "Card", 0.20, 11.0, "DOMESTIC"),
            ("Razorpay_Gateway", "Card_Switch_Rail", "Card", 0.20, 9.0, "DOMESTIC"),
            ("Kotak_Bank", "Card_Switch_Rail", "Card", 0.55, 18.0, "DOMESTIC"),
            ("Axis_Bank", "Card_Switch_Rail", "Card", 0.38, 14.0, "DOMESTIC"),
            ("Bank_of_Baroda", "Card_Switch_Rail", "Card", 0.42, 16.0, "DOMESTIC"),
            ("PNB_Bank", "Card_Switch_Rail", "Card", 0.32, 13.0, "DOMESTIC"),
            ("SBI_Bank", "Card_Switch_Rail", "Card", 0.28, 12.0, "DOMESTIC"),
            ("HDFC_Bank", "Card_Switch_Rail", "Card", 0.30, 11.5, "DOMESTIC"),
            ("ICICI_Bank", "Card_Switch_Rail", "Card", 0.34, 12.5, "DOMESTIC"),
            ("Card_Switch_Rail", "PNB_Bank", "Card", 0.22, 10.0, "DOMESTIC"),
            ("Card_Switch_Rail", "ICICI_Bank", "Card", 0.24, 10.5, "DOMESTIC"),
            ("Card_Switch_Rail", "HDFC_Bank", "Card", 0.23, 10.0, "DOMESTIC"),
            ("Card_Switch_Rail", "SBI_Bank", "Card", 0.21, 9.5, "DOMESTIC"),
            ("Card_Switch_Rail", "Axis_Bank", "Card", 0.25, 11.0, "DOMESTIC"),
            ("Card_Switch_Rail", "Kotak_Bank", "Card", 0.26, 11.5, "DOMESTIC"),
            ("Card_Switch_Rail", "Bank_of_Baroda", "Card", 0.28, 12.0, "DOMESTIC"),
            ("PNB_Bank", "Merchant", "Card", 0.15, 7.0, "DOMESTIC"),
            ("ICICI_Bank", "Merchant", "Card", 0.16, 7.5, "DOMESTIC"),
            ("HDFC_Bank", "Merchant", "Card", 0.15, 7.0, "DOMESTIC"),
            ("SBI_Bank", "Merchant", "Card", 0.14, 6.8, "DOMESTIC"),
            ("Axis_Bank", "Merchant", "Card", 0.17, 8.0, "DOMESTIC"),
            ("Kotak_Bank", "Merchant", "Card", 0.18, 8.5, "DOMESTIC"),
            ("Bank_of_Baroda", "Merchant", "Card", 0.19, 9.0, "DOMESTIC"),

            # NetBanking / RBI NEFT Grid Corridor
            ("Customer", "Razorpay_Gateway", "Netbanking", 0.25, 15.0, "DOMESTIC"),
            ("Kotak_Bank", "Razorpay_Gateway", "Netbanking", 0.40, 18.0, "DOMESTIC"),
            ("Axis_Bank", "Razorpay_Gateway", "Netbanking", 0.45, 20.0, "DOMESTIC"),
            ("Bank_of_Baroda", "Razorpay_Gateway", "Netbanking", 0.48, 22.0, "DOMESTIC"),
            ("SBI_Bank", "Razorpay_Gateway", "Netbanking", 0.35, 16.0, "DOMESTIC"),
            ("HDFC_Bank", "Razorpay_Gateway", "Netbanking", 0.38, 17.0, "DOMESTIC"),
            ("ICICI_Bank", "Razorpay_Gateway", "Netbanking", 0.42, 19.0, "DOMESTIC"),
            ("PNB_Bank", "Razorpay_Gateway", "Netbanking", 0.46, 21.0, "DOMESTIC"),
            ("Kotak_Bank", "Axis_Bank", "Netbanking", 0.22, 12.0, "DOMESTIC"),
            ("Axis_Bank", "Bank_of_Baroda", "Netbanking", 0.24, 13.0, "DOMESTIC"),
            ("Bank_of_Baroda", "PNB_Bank", "Netbanking", 0.20, 11.5, "DOMESTIC"),
            ("SBI_Bank", "HDFC_Bank", "Netbanking", 0.18, 11.0, "DOMESTIC"),
            ("HDFC_Bank", "ICICI_Bank", "Netbanking", 0.21, 11.5, "DOMESTIC"),
            ("Axis_Bank", "ICICI_Bank", "Netbanking", 0.30, 15.0, "DOMESTIC"),
            ("Razorpay_Gateway", "RBI_NEFT_Grid", "Netbanking", 0.30, 14.0, "DOMESTIC"),
            ("Kotak_Bank", "RBI_NEFT_Grid", "Netbanking", 0.85, 28.0, "DOMESTIC"),
            ("Axis_Bank", "RBI_NEFT_Grid", "Netbanking", 0.58, 22.0, "DOMESTIC"),
            ("Bank_of_Baroda", "RBI_NEFT_Grid", "Netbanking", 0.62, 24.0, "DOMESTIC"),
            ("PNB_Bank", "RBI_NEFT_Grid", "Netbanking", 0.50, 20.0, "DOMESTIC"),
            ("SBI_Bank", "RBI_NEFT_Grid", "Netbanking", 0.44, 18.0, "DOMESTIC"),
            ("HDFC_Bank", "RBI_NEFT_Grid", "Netbanking", 0.46, 17.5, "DOMESTIC"),
            ("ICICI_Bank", "RBI_NEFT_Grid", "Netbanking", 0.52, 19.0, "DOMESTIC"),
            ("RBI_NEFT_Grid", "PNB_Bank", "Netbanking", 0.35, 15.0, "DOMESTIC"),
            ("RBI_NEFT_Grid", "ICICI_Bank", "Netbanking", 0.38, 16.0, "DOMESTIC"),
            ("RBI_NEFT_Grid", "HDFC_Bank", "Netbanking", 0.36, 15.0, "DOMESTIC"),
            ("RBI_NEFT_Grid", "SBI_Bank", "Netbanking", 0.34, 14.5, "DOMESTIC"),
            ("RBI_NEFT_Grid", "Axis_Bank", "Netbanking", 0.40, 17.0, "DOMESTIC"),
            ("RBI_NEFT_Grid", "Kotak_Bank", "Netbanking", 0.42, 17.5, "DOMESTIC"),
            ("RBI_NEFT_Grid", "Bank_of_Baroda", "Netbanking", 0.45, 18.5, "DOMESTIC"),
            ("PNB_Bank", "Merchant", "Netbanking", 0.25, 11.0, "DOMESTIC"),
            ("ICICI_Bank", "Merchant", "Netbanking", 0.27, 11.5, "DOMESTIC"),
            ("HDFC_Bank", "Merchant", "Netbanking", 0.25, 11.0, "DOMESTIC"),
            ("SBI_Bank", "Merchant", "Netbanking", 0.23, 10.5, "DOMESTIC"),
            ("Axis_Bank", "Merchant", "Netbanking", 0.28, 12.0, "DOMESTIC"),
            ("Kotak_Bank", "Merchant", "Netbanking", 0.30, 12.5, "DOMESTIC"),
            ("Bank_of_Baroda", "Merchant", "Netbanking", 0.32, 13.0, "DOMESTIC"),
        ]
        cursor.executemany(
            "INSERT INTO routing_edges (source_node, target_node, payment_channel, cost_inr, latency_ms, corridor) VALUES (?, ?, ?, ?, ?, ?)",
            edges,
        )

    conn.commit()
    conn.close()


def log_transaction(amount, fraud_status, chosen_route, total_fee, latency_ms, corridor="DOMESTIC"):
    conn = get_connection()
    cursor = conn.cursor()
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute(
        "INSERT INTO transaction_logs (timestamp, amount, fraud_status, chosen_route, total_fee, latency_ms, corridor) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (ts, amount, fraud_status, chosen_route, total_fee, latency_ms, corridor),
    )
    conn.commit()
    conn.close()


def get_recent_logs(limit=25):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM transaction_logs ORDER BY id DESC LIMIT ?", (limit,))
    rows = cursor.fetchall()
    conn.close()
    return rows
