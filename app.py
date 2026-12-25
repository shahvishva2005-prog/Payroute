import os
import traceback
from datetime import datetime
from flask import Flask, render_template, request, session, redirect, url_for

from router import BANK_NODES, compute_domestic_routes

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "payroute-dev-secret-key-2026")

# Register Domestic PA Operations blueprint (/ops) if present
try:
    from payment_blueprint import payment_bp
    app.register_blueprint(payment_bp)
except Exception:
    pass

# Import international router module if present
try:
    import intl_router
except Exception:
    intl_router = None

INITIAL_WALLET_INR = 10_000_000.00


def _ensure_session_defaults():
    if "wallet_balance" not in session:
        session["wallet_balance"] = INITIAL_WALLET_INR
    if "audit_logs" not in session:
        session["audit_logs"] = []


def _record_audit_log(entry: dict):
    logs = session.get("audit_logs", [])
    logs.insert(0, entry)
    session["audit_logs"] = logs[:50]
    session.modified = True


def _get_intl_countries():
    if not intl_router:
        return []
    return getattr(intl_router, "COUNTRIES", getattr(intl_router, "COUNTRY_LIST", []))


def _get_intl_providers():
    if not intl_router:
        return {}
    return getattr(intl_router, "PROVIDERS", {})


# ---------------------------------------------------------------------------
# Core & Domestic Routes (with diverging hops from router.py)
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    _ensure_session_defaults()
    return render_template("index.html", balance=session["wallet_balance"])


@app.route("/checkout")
def checkout():
    _ensure_session_defaults()
    bal = session["wallet_balance"]
    return render_template(
        "checkout.html",
        banks=BANK_NODES,
        balance=bal,
        wallet_balance=bal,
    )


@app.route("/process_payment", methods=["POST"])
def process_payment():
    _ensure_session_defaults()

    try:
        amount = float(request.form.get("amount", 0))
    except (TypeError, ValueError):
        amount = 0.0

    payer_bank = request.form.get("payer_bank", "SBI_Bank")
    escrow_bank = request.form.get("escrow_bank", "HDFC_Bank")
    mode = request.form.get("mode", "UPI")
    objective = request.form.get("objective", "balanced").lower()

    if amount <= 0:
        return render_template(
            "route_monitor.html",
            status="FAILED",
            corridor="DOMESTIC",
            reason="Please enter a valid payment amount greater than ₹0.",
        )

    routes = compute_domestic_routes(
        payer_bank=payer_bank,
        escrow_bank=escrow_bank,
        mode=mode,
        objective=objective,
    )

    dijkstra_res = routes["dijkstra"]
    greedy_res = routes["greedy"]
    bfs_res = routes["bfs"]

    if not dijkstra_res["path"]:
        return render_template(
            "route_monitor.html",
            status="FAILED",
            corridor="DOMESTIC",
            reason="No valid routing path could be found between the selected banks.",
        )

    prev_balance = float(session["wallet_balance"])
    total_deducted = round(amount + dijkstra_res["total_cost"], 2)

    if total_deducted > prev_balance:
        return render_template(
            "route_monitor.html",
            status="FAILED",
            corridor="DOMESTIC",
            reason=f"Insufficient balance. Required ₹{total_deducted:,.2f}, available ₹{prev_balance:,.2f}.",
        )

    new_balance = round(prev_balance - total_deducted, 2)
    session["wallet_balance"] = new_balance

    _record_audit_log({
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "corridor": "DOMESTIC",
        "mode": mode,
        "objective": objective,
        "payer_bank": payer_bank,
        "escrow_bank": escrow_bank,
        "amount": round(amount, 2),
        "tariff": dijkstra_res["total_cost"],
        "latency": f"{dijkstra_res['total_latency']} ms",
        "hops": dijkstra_res["hops"],
        "algorithm": dijkstra_res["algorithm"],
        "path": dijkstra_res["path_display"],
        "status": "SUCCESS",
    })

    return render_template(
        "route_monitor.html",
        status="SUCCESS",
        corridor="DOMESTIC",
        amount=round(amount, 2),
        mode=mode,
        objective=objective,
        payer_bank=payer_bank,
        escrow_bank=escrow_bank,
        prev_balance=prev_balance,
        new_balance=new_balance,
        balance=new_balance,
        dijkstra=dijkstra_res,
        greedy=greedy_res,
        bfs=bfs_res,
        edge_weights=routes["edge_weights"],
        edge_latencies=routes["edge_latencies"],
    )


@app.route("/audit_logs")
def audit_logs():
    _ensure_session_defaults()
    return render_template(
        "audit_logs.html",
        logs=session.get("audit_logs", []),
        balance=session["wallet_balance"],
    )


@app.route("/reset_wallet", methods=["POST"])
def reset_wallet():
    session["wallet_balance"] = INITIAL_WALLET_INR
    session["audit_logs"] = []
    session.modified = True
    return redirect(url_for("checkout"))


# ---------------------------------------------------------------------------
# International Corridor Routes (Steps 1 -> 2 -> 3 -> 4)
# ---------------------------------------------------------------------------

@app.route("/checkout/international")
def checkout_international():
    _ensure_session_defaults()
    bal = session["wallet_balance"]
    return render_template(
        "checkout_intl.html",
        balance=bal,
        wallet_balance=bal,
        wallet_currency="INR",
    )


@app.route("/checkout/international/gateway")
def checkout_international_gateway():
    _ensure_session_defaults()
    bal = session["wallet_balance"]
    method = request.args.get("method", "EXPRESS")
    return render_template(
        "checkout_intl_gateway.html",
        method=method,
        countries=_get_intl_countries(),
        providers=_get_intl_providers(),
        balance=bal,
        wallet_balance=bal,
        wallet_currency="INR",
    )


@app.route("/checkout/international/process", methods=["POST"])
def process_international():
    _ensure_session_defaults()
    try:
        if not intl_router:
            return render_template(
                "route_monitor.html",
                status="FAILED",
                corridor="INTERNATIONAL",
                reason="International router module (intl_router.py) could not be loaded.",
            )

        # Call whichever entry function your intl_router.py exposes
        runner = getattr(intl_router, "compute_international_routes", None) or getattr(
            intl_router, "run_international_routing", None
        )
        if not runner:
            return render_template(
                "route_monitor.html",
                status="FAILED",
                corridor="INTERNATIONAL",
                reason="Original international routing function was not found in intl_router.py.",
            )

        result = runner(request.form)
        session["last_intl_run"] = result
        session.modified = True

        return render_template("route_monitor_intl.html", **result)
    except Exception:
        return f"<pre>{traceback.format_exc()}</pre>", 500


@app.route("/checkout/international/comparison")
def international_comparison():
    _ensure_session_defaults()
    last_run = session.get("last_intl_run")
    if not last_run:
        return redirect(url_for("checkout_international_gateway"))
    return render_template(
        "intl_comparison.html",
        run=last_run["run"],
        providers=last_run["providers"],
        summary=last_run["summary"],
        balance=session["wallet_balance"],
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
