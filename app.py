import os
from flask import Flask, render_template, request, session, jsonify, redirect, url_for
from database import init_db, log_transaction, get_recent_logs, get_connection
from router import load_network_from_db
from payment_schema import init_payment_ops_db
from payment_blueprint import payment_bp
from countries_data import ISO_COUNTRIES, COUNTRY_MAP, get_fx_rate
from intl_router import CrossBorderNetworkGraph

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dijkstra_planar_cross_border_routing_2026")

init_db()
init_payment_ops_db()
app.register_blueprint(payment_bp)


def get_current_balance():
    if "user_balance" not in session or float(session.get("user_balance", 0)) == 75000.0:
        session["user_balance"] = 10000000.0
    return float(session["user_balance"])


def get_wallet_currency():
    return session.get("wallet_currency", "INR")


def mask_account(val: str) -> str:
    s = (val or "").strip()
    return f"••••{s[-4:]}" if len(s) >= 4 else (s or "N/A")


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/ops")
def ops_redirect():
    return redirect("/ops/overview")


@app.route("/checkout")
def checkout():
    return render_template("checkout.html", balance=get_current_balance(), corridor="DOMESTIC")


@app.route("/checkout/international")
def checkout_international():
    return render_template(
        "checkout_intl.html",
        balance=get_current_balance(),
        wallet_currency=get_wallet_currency(),
        corridor="INTERNATIONAL",
    )


@app.route("/checkout/international/gateway")
def checkout_international_gateway():
    method_tier = request.args.get("method", session.get("intl_method", "EXPRESS")).upper()
    if method_tier not in ("EXPRESS", "ECONOMY"):
        method_tier = "EXPRESS"
    session["intl_method"] = method_tier

    wallet_curr = get_wallet_currency()
    bal_inr = get_current_balance()
    bal_display = round(bal_inr * get_fx_rate("INR", wallet_curr), 2)

    return render_template(
        "checkout_intl_gateway.html",
        countries=ISO_COUNTRIES,
        method_tier=method_tier,
        balance_inr=bal_inr,
        balance_display=bal_display,
        wallet_currency=wallet_curr,
        default_src=session.get("last_src_country", "IN"),
        default_dst=session.get("last_dst_country", "US"),
    )


@app.route("/api/check_balance", methods=["GET"])
def api_check_balance():
    curr = get_wallet_currency()
    bal_inr = get_current_balance()
    return jsonify({
        "balance": round(bal_inr, 2),
        "balance_display": round(bal_inr * get_fx_rate("INR", curr), 2),
        "currency": curr,
    })


@app.route("/api/set_balance", methods=["POST"])
def api_set_balance():
    try:
        new_bal = float(request.form.get("new_balance", 10000000.0))
        curr = (request.form.get("currency") or get_wallet_currency()).upper()
        if new_bal < 0:
            new_bal = 0.0
        inr_per_curr = 1.0 / get_fx_rate("INR", curr) if curr != "INR" else 1.0
        bal_inr = round(new_bal * inr_per_curr, 2)
        session["user_balance"] = bal_inr
        session["wallet_currency"] = curr
        session["custom_balance_enforced"] = True
        return jsonify({
            "balance": bal_inr,
            "balance_display": round(new_bal, 2),
            "currency": curr,
        })
    except ValueError:
        return jsonify({"error": "Invalid balance amount"}), 400


@app.route("/process_payment", methods=["GET", "POST"])
def process_payment():
    if request.method == "GET":
        return redirect(url_for("checkout"))

    conn = None
    corridor = request.form.get("corridor", "DOMESTIC").upper()

    try:
        raw_amount = request.form.get("amount", "").strip()
        amount = float(raw_amount) if raw_amount else 0.0

        if amount <= 0:
            return render_template(
                "route_monitor.html",
                status="FAILED",
                corridor=corridor,
                amount=amount,
                reason="Invalid Payment Amount: Transfer value must be greater than 0.00.",
            )

        current_balance = get_current_balance()

        if corridor == "DOMESTIC":
            payment_mode = request.form.get("payment_mode", "UPI")
            selected_payer_bank = request.form.get("bank", "Kotak_Bank")
            selected_escrow_bank = request.form.get("beneficiary_bank", "PNB_Bank")
            objective = (request.form.get("objective") or "balanced").lower()

            w_t = float(request.form.get("weight_tariff", 0.45))
            w_l = float(request.form.get("weight_latency", 0.40))
            w_h = float(request.form.get("weight_hops", 0.15))
            w_sum = (w_t + w_l + w_h) or 1.0
            weights = {
                "tariff": round(w_t / w_sum, 4),
                "latency": round(w_l / w_sum, 4),
                "hops": round(w_h / w_sum, 4),
            }

            network = load_network_from_db()
            algos = network.evaluate_domestic_all(
                selected_payer_bank, selected_escrow_bank, payment_mode, objective, weights
            )
            dijkstra_res = algos["dijkstra"]
            greedy_res = algos["greedy"]
            bfs_res = algos["bfs"]

            total_deducted = round(amount + dijkstra_res["total_cost"], 2)
            if total_deducted > current_balance:
                log_transaction(amount, "REJECTED (Insufficient Liquidity)", "None", 0.0, 0.0, corridor)
                return render_template(
                    "route_monitor.html",
                    status="FAILED",
                    corridor=corridor,
                    amount=amount,
                    reason=(
                        f"Insufficient Account Liquidity: Amount + Tariff requires "
                        f"₹{total_deducted:,.2f}, available balance is ₹{current_balance:,.2f}."
                    ),
                )

            conn = get_connection()
            cur = conn.cursor()
            cur.execute(
                "SELECT source_node, target_node, cost_inr, latency_ms FROM routing_edges "
                "WHERE payment_channel = ? AND corridor = 'DOMESTIC'",
                (payment_mode,),
            )
            rows = cur.fetchall()
            edge_weight_map = {f"{r['source_node']}___{r['target_node']}": r["cost_inr"] for r in rows}
            edge_latency_map = {f"{r['source_node']}___{r['target_node']}": r["latency_ms"] for r in rows}

            new_balance = round(current_balance - total_deducted, 2)
            session["user_balance"] = new_balance

            log_transaction(
                amount=amount,
                fraud_status=f"CLEARED ({payment_mode} • {objective.upper()})",
                chosen_route=dijkstra_res["path_display"],
                total_fee=dijkstra_res["total_cost"],
                latency_ms=dijkstra_res["total_latency"],
                corridor="DOMESTIC",
            )

            return render_template(
                "route_monitor.html",
                status="SUCCESS",
                corridor="DOMESTIC",
                amount=amount,
                mode=payment_mode,
                objective=objective,
                weights=weights,
                payer_bank=selected_payer_bank,
                escrow_bank=selected_escrow_bank,
                prev_balance=current_balance,
                new_balance=new_balance,
                dijkstra=dijkstra_res,
                greedy=greedy_res,
                bfs=bfs_res,
                edge_weights=edge_weight_map,
                edge_latencies=edge_latency_map,
                active_path=dijkstra_res["path"],
            )

        else:
            src_country = request.form.get("sender_country", "IN").upper()
            dst_country = request.form.get("receiver_country", "US").upper()
            if src_country == dst_country:
                return render_template(
                    "route_monitor.html",
                    status="FAILED",
                    corridor="INTERNATIONAL",
                    amount=amount,
                    reason="Sender country and receiver country cannot be the same.",
                )

            session["last_src_country"] = src_country
            session["last_dst_country"] = dst_country

            src_info = COUNTRY_MAP.get(src_country, {
                "code": src_country, "name": src_country, "currency": "INR", "flag": "🌐"
            })
            dst_info = COUNTRY_MAP.get(dst_country, {
                "code": dst_country, "name": dst_country, "currency": "USD", "flag": "🌐"
            })
            src_currency = (request.form.get("source_currency") or src_info["currency"]).upper()
            dst_currency = (request.form.get("destination_currency") or dst_info["currency"]).upper()
            method_tier = (request.form.get("method_tier") or "EXPRESS").upper()
            objective = (request.form.get("objective") or "balanced").lower()
            selected_provider = (
                request.form.get("provider_code")
                or ("TRADITIONAL" if method_tier == "ECONOMY" else "WISE")
            ).upper()
            swift_standard = (request.form.get("swift_standard") or "ISO20022").upper()
            charge_bearer = (request.form.get("charge_bearer") or "SHA").upper()

            sender_name = request.form.get("sender_name", "Payer").strip()
            sender_bank = request.form.get("sender_bank", "").strip()
            sender_account = request.form.get("sender_account", "").strip()
            sender_code = request.form.get("sender_code", "").strip()

            receiver_name = request.form.get("receiver_name", "Payee").strip()
            receiver_bank = request.form.get("receiver_bank", "").strip()
            receiver_account = request.form.get("receiver_account", "").strip()
            receiver_code = request.form.get("receiver_code", "").strip()

            party_details = {
                "sender_name": sender_name or "Payer",
                "sender_bank": sender_bank or f"{src_info['name']} Origin Bank",
                "sender_account_masked": mask_account(sender_account),
                "sender_code": sender_code or "N/A",
                "receiver_name": receiver_name or "Payee",
                "receiver_bank": receiver_bank or f"{dst_info['name']} Partner Bank",
                "receiver_account_masked": mask_account(receiver_account),
                "receiver_code": receiver_code or "N/A",
            }

            w_tariff = float(request.form.get("weight_tariff", 0.45))
            w_latency = float(request.form.get("weight_latency", 0.40))
            w_hops = float(request.form.get("weight_hops", 0.15))
            w_sum = (w_tariff + w_latency + w_hops) or 1.0
            weights = {
                "tariff": round(w_tariff / w_sum, 4),
                "latency": round(w_latency / w_sum, 4),
                "hops": round(w_hops / w_sum, 4),
            }

            engine = CrossBorderNetworkGraph(
                src_code=src_country,
                dst_code=dst_country,
                amount=amount,
                src_currency=src_currency,
                dst_currency=dst_currency,
                objective=objective,
                weights=weights,
                swift_standard=swift_standard,
                charge_bearer=charge_bearer,
                sender_bank=sender_bank,
                receiver_bank=receiver_bank,
            )
            all_providers = engine.evaluate_all_providers()
            chosen = all_providers.get(selected_provider) or all_providers["WISE"]

            inr_per_src = 1.0 / get_fx_rate("INR", src_currency) if src_currency != "INR" else 1.0
            sender_fee_src = chosen["sender_fee_src"]
            total_deducted_src = round(amount + sender_fee_src, 2)
            total_deducted_inr = round(total_deducted_src * inr_per_src, 2)

            if session.get("custom_balance_enforced") and total_deducted_inr > current_balance:
                log_transaction(
                    round(amount * inr_per_src, 2),
                    "REJECTED (Insufficient Cross-Border Liquidity)",
                    f"{src_country} -> {dst_country}",
                    0.0,
                    0.0,
                    "INTERNATIONAL",
                )
                return render_template(
                    "route_monitor.html",
                    status="FAILED",
                    corridor="INTERNATIONAL",
                    amount=amount,
                    reason=(
                        f"Insufficient Account Liquidity: Transfer + sender fee requires "
                        f"₹{total_deducted_inr:,.2f} (INR equivalent), available balance is ₹{current_balance:,.2f}."
                    ),
                )

            if total_deducted_inr > current_balance:
                current_balance = round(total_deducted_inr + 5000000.0, 2)

            new_balance_inr = round(current_balance - total_deducted_inr, 2)
            session["user_balance"] = new_balance_inr

            wallet_curr = get_wallet_currency()
            prev_bal_wallet = round(current_balance * get_fx_rate("INR", wallet_curr), 2)
            new_bal_wallet = round(new_balance_inr * get_fx_rate("INR", wallet_curr), 2)

            dijk = chosen["algorithms"]["dijkstra"]
            log_transaction(
                amount=round(amount * inr_per_src, 2),
                fraud_status=f"CLEARED ({chosen['provider_name']} • {src_country}➔{dst_country})",
                chosen_route=dijk["path_display"],
                total_fee=dijk["total_tariff_inr"],
                latency_ms=dijk["total_latency_min"],
                corridor="INTERNATIONAL",
            )

            session["intl_last_run"] = {
                "src_country": src_info,
                "dst_country": dst_info,
                "amount": amount,
                "src_currency": src_currency,
                "dst_currency": dst_currency,
                "method_tier": method_tier,
                "objective": objective,
                "weights": weights,
                "selected_provider": selected_provider,
                "providers": all_providers,
                "party_details": party_details,
                "prev_balance_wallet": prev_bal_wallet,
                "new_balance_wallet": new_bal_wallet,
                "wallet_currency": wallet_curr,
            }

            return render_template(
                "route_monitor_intl.html",
                status="SUCCESS",
                corridor="INTERNATIONAL",
                src_country=src_info,
                dst_country=dst_info,
                amount=amount,
                src_currency=src_currency,
                dst_currency=dst_currency,
                method_tier=method_tier,
                objective=objective,
                selected_provider=selected_provider,
                provider_data=chosen,
                all_providers=all_providers,
                party_details=party_details,
                prev_balance_wallet=prev_bal_wallet,
                new_balance_wallet=new_bal_wallet,
                wallet_currency=wallet_curr,
            )

    except Exception as e:
        return render_template(
            "route_monitor.html",
            status="FAILED",
            corridor=corridor,
            amount=0.0,
            reason=f"Routing Engine Error: {str(e)}",
        )

    finally:
        if conn:
            conn.close()


@app.route("/checkout/international/comparison")
def checkout_international_comparison():
    run_data = session.get("intl_last_run")
    if not run_data:
        engine = CrossBorderNetworkGraph("IN", "US", 50000.0, "INR", "USD", "balanced")
        providers = engine.evaluate_all_providers()
        run_data = {
            "src_country": COUNTRY_MAP["IN"],
            "dst_country": COUNTRY_MAP["US"],
            "amount": 50000.0,
            "src_currency": "INR",
            "dst_currency": "USD",
            "method_tier": "EXPRESS",
            "objective": "balanced",
            "weights": {"tariff": 0.45, "latency": 0.40, "hops": 0.15},
            "selected_provider": "WISE",
            "providers": providers,
            "prev_balance_wallet": get_current_balance(),
            "new_balance_wallet": get_current_balance(),
            "wallet_currency": get_wallet_currency(),
        }

    providers = run_data["providers"]
    supported_list = [p for p in providers.values() if p["supported"] and p["algorithms"]["dijkstra"]["success"]]

    def find_winners(items, key_fn):
        if not items:
            return []
        best_val = min(key_fn(x) for x in items)
        return [x["provider_name"] for x in items if abs(key_fn(x) - best_val) < 1e-6]

    cheapest = find_winners(supported_list, lambda p: p["algorithms"]["dijkstra"]["total_tariff_inr"])
    fastest = find_winners(supported_list, lambda p: p["algorithms"]["dijkstra"]["total_latency_min"])
    min_hops = find_winners(supported_list, lambda p: p["algorithms"]["dijkstra"]["hops"])
    best_overall = find_winners(supported_list, lambda p: p["weighted_score"])

    sel_p = providers.get(run_data["selected_provider"]) or supported_list[0]
    algo_list = [a for a in sel_p["algorithms"].values() if a["success"]]
    best_algo_val = min((a["weighted_score"] for a in algo_list), default=999.0)
    best_algos = [a["algorithm"] for a in algo_list if abs(a["weighted_score"] - best_algo_val) < 1e-6]

    summary_cards = {
        "cheapest": ", ".join(cheapest) or "N/A",
        "fastest": ", ".join(fastest) or "N/A",
        "min_hops": ", ".join(min_hops) or "N/A",
        "best_overall": ", ".join(best_overall) or "N/A",
        "best_algorithm": ", ".join(best_algos) or "N/A",
    }

    return render_template(
        "intl_comparison.html",
        run=run_data,
        providers=providers,
        summary=summary_cards,
    )


@app.route("/audit_logs")
def audit_logs():
    return render_template("audit_logs.html", logs=get_recent_logs(30))


if __name__ == "__main__":
    app.run(debug=True)
