import heapq
from collections import deque
from countries_data import ISO_COUNTRIES, COUNTRY_MAP, get_fx_rate

COUNTRIES = ISO_COUNTRIES

COUNTRY_BANKS = {
    "IN": {
        "origin": "HDFC Bank",
        "alt_gate": "ICICI Card Gate",
        "local_rail": "NPCI / IMPS Rail",
        "intermediary": "SBI Nostro Desk (IN)",
        "payout": "SBI Partner Bank",
        "clearing": "RBI NEFT Clearing",
        "code_label": "IFSC Code",
        "code_placeholder": "e.g. HDFC0000123",
        "banks": ["HDFC Bank", "State Bank of India (SBI)", "ICICI Bank", "Axis Bank", "Kotak Mahindra Bank", "Punjab National Bank (PNB)", "Bank of Baroda"],
    },
    "US": {
        "origin": "JPMorgan Chase",
        "alt_gate": "Visa Direct Gate",
        "local_rail": "ACH Inflow Rail",
        "intermediary": "BNY Mellon NY",
        "payout": "Citibank NA",
        "clearing": "Fedwire Clearing",
        "code_label": "ABA Routing Number",
        "code_placeholder": "e.g. 021000021",
        "banks": ["JPMorgan Chase", "Citibank NA", "Bank of America", "Wells Fargo", "BNY Mellon", "Goldman Sachs"],
    },
    "GB": {
        "origin": "Barclays Bank",
        "alt_gate": "Mastercard Send",
        "local_rail": "Faster Payments (FPS)",
        "intermediary": "Standard Chartered London",
        "payout": "HSBC UK",
        "clearing": "CHAPS Clearing",
        "code_label": "Sort Code / IBAN",
        "code_placeholder": "e.g. 20-00-00",
        "banks": ["Barclays Bank", "HSBC UK", "Lloyds Bank", "NatWest", "Standard Chartered UK"],
    },
    "EU": {
        "origin": "Deutsche Bank",
        "alt_gate": "EuroCard Gate",
        "local_rail": "SEPA Instant",
        "intermediary": "Commerzbank Frankfurt",
        "payout": "BNP Paribas",
        "clearing": "TARGET2 Clearing",
        "code_label": "IBAN / BIC",
        "code_placeholder": "e.g. DE89370400440532013000",
        "banks": ["Deutsche Bank", "BNP Paribas", "ING Bank", "Santander", "Commerzbank"],
    },
    "DE": {
        "origin": "Deutsche Bank",
        "alt_gate": "EuroCard Gate",
        "local_rail": "SEPA Instant",
        "intermediary": "Commerzbank Frankfurt",
        "payout": "Commerzbank",
        "clearing": "Bundesbank Clearing",
        "code_label": "IBAN / BIC",
        "code_placeholder": "e.g. DE89370400440532013000",
        "banks": ["Deutsche Bank", "Commerzbank", "DZ Bank", "Sparkasse"],
    },
    "FR": {
        "origin": "BNP Paribas",
        "alt_gate": "Carte Bancaire Gate",
        "local_rail": "SEPA Instant",
        "intermediary": "Credit Agricole CIB",
        "payout": "Societe Generale",
        "clearing": "STET Clearing",
        "code_label": "IBAN / BIC",
        "code_placeholder": "e.g. FR7630006000011234567890189",
        "banks": ["BNP Paribas", "Societe Generale", "Credit Agricole", "BPCE"],
    },
    "BR": {
        "origin": "Itau Unibanco",
        "alt_gate": "Elo Card Gate",
        "local_rail": "Pix Instant Rail",
        "intermediary": "Banco Bradesco NY",
        "payout": "Banco do Brasil",
        "clearing": "STR Clearing",
        "code_label": "ISPB / Agency Code",
        "code_placeholder": "e.g. 60701190",
        "banks": ["Itau Unibanco", "Banco do Brasil", "Bradesco", "Santander Brasil", "Nubank"],
    },
    "AE": {
        "origin": "Emirates NBD",
        "alt_gate": "Jaywan Card Gate",
        "local_rail": "UAEFTS / Aani",
        "intermediary": "Mashreq Correspondent Desk",
        "payout": "First Abu Dhabi Bank",
        "clearing": "CBUAE Clearing",
        "code_label": "IBAN / SWIFT",
        "code_placeholder": "e.g. AE070331234567890123456",
        "banks": ["Emirates NBD", "First Abu Dhabi Bank (FAB)", "ADCB", "Mashreq Bank", "Dubai Islamic Bank"],
    },
    "SG": {
        "origin": "DBS Bank",
        "alt_gate": "NETS Card Gate",
        "local_rail": "FAST / PayNow",
        "intermediary": "UOB Regional Clearing",
        "payout": "OCBC Bank",
        "clearing": "MEPS+ Clearing",
        "code_label": "SWIFT / Bank Code",
        "code_placeholder": "e.g. DBSSSGSG",
        "banks": ["DBS Bank", "OCBC Bank", "UOB", "Citibank Singapore"],
    },
    "AU": {
        "origin": "Commonwealth Bank",
        "alt_gate": "eftpos Card Gate",
        "local_rail": "NPP / PayID",
        "intermediary": "Westpac Correspondent",
        "payout": "ANZ Bank",
        "clearing": "RBA Clearing",
        "code_label": "BSB Code",
        "code_placeholder": "e.g. 062-000",
        "banks": ["Commonwealth Bank", "ANZ Bank", "Westpac", "NAB"],
    },
    "CA": {
        "origin": "RBC Royal Bank",
        "alt_gate": "Interac Card Gate",
        "local_rail": "Interac e-Transfer",
        "intermediary": "Scotiabank Correspondent",
        "payout": "TD Bank",
        "clearing": "Lynx Clearing",
        "code_label": "Transit / Institution No.",
        "code_placeholder": "e.g. 00003-003",
        "banks": ["RBC Royal Bank", "TD Bank", "Scotiabank", "BMO", "CIBC"],
    },
    "JP": {
        "origin": "MUFG Bank",
        "alt_gate": "JCB Card Gate",
        "local_rail": "Zengin System",
        "intermediary": "SMBC Global Clearing",
        "payout": "Mizuho Bank",
        "clearing": "BOJ-NET Clearing",
        "code_label": "Zengin / SWIFT Code",
        "code_placeholder": "e.g. BOTKJPJT",
        "banks": ["MUFG Bank", "Mizuho Bank", "Sumitomo Mitsui (SMBC)", "Resona Bank"],
    },
    "MX": {
        "origin": "BBVA Mexico",
        "alt_gate": "Carnet Card Gate",
        "local_rail": "SPEI Rail",
        "intermediary": "Banamex Correspondent",
        "payout": "Banorte",
        "clearing": "Banxico Clearing",
        "code_label": "CLABE (18 digits)",
        "code_placeholder": "e.g. 012180001234567890",
        "banks": ["BBVA Mexico", "Banorte", "Citibanamex", "Santander Mexico"],
    },
}

PROVIDERS = {
    "WISE": {
        "name": "Wise",
        "category": "Digital FX Pool",
        "architecture": "Mid-Market Local Liquidity Pool + Intermediary Tie-Up",
        "fx_spread": 0.003,
        "supported": True,
        "availability_note": "Full API Corridor",
        "swift_standard": None,
        "charge_bearer": None,
    },
    "REMITLY": {
        "name": "Remitly",
        "category": "Digital Transfer",
        "architecture": "Express Payout Partner Network + Intermediary Tie-Up",
        "fx_spread": 0.008,
        "supported": True,
        "availability_note": "Express Corridor Active",
        "swift_standard": None,
        "charge_bearer": None,
    },
    "WESTERN_UNION": {
        "name": "Western Union",
        "category": "Retail & Digital",
        "architecture": "Global Agent & Settlement Hub + Intermediary Tie-Up",
        "fx_spread": 0.015,
        "supported": True,
        "availability_note": "Retail + Bank Payout",
        "swift_standard": None,
        "charge_bearer": None,
    },
    "SWIFT": {
        "name": "Traditional SWIFT",
        "category": "Correspondent Bank",
        "architecture": "ISO 20022 Multi-Correspondent Chain (With Intermediary)",
        "fx_spread": 0.025,
        "supported": True,
        "availability_note": "Wire Settlement (T+1)",
        "swift_standard": "ISO 20022 (pacs.008)",
        "charge_bearer": "SHA",
    },
}

OBJECTIVE_WEIGHTS = {
    "balanced": {"tariff": 0.45, "latency": 0.40, "hops": 0.15},
    "tariff": {"tariff": 0.80, "latency": 0.15, "hops": 0.05},
    "latency": {"tariff": 0.15, "latency": 0.80, "hops": 0.05},
    "hops": {"tariff": 0.05, "latency": 0.05, "hops": 0.90},
}


def get_country_banks(country: dict) -> dict:
    code = country["code"]
    name = country["name"]
    return COUNTRY_BANKS.get(code, {
        "origin": f"{name} Origin Bank",
        "alt_gate": f"{code} Card Gateway",
        "local_rail": f"{code} Local Rail",
        "intermediary": f"{code} Correspondent Bank",
        "payout": f"{name} Partner Bank",
        "clearing": f"{code} Central Clearing",
        "code_label": "IBAN / SWIFT / BIC",
        "code_placeholder": f"e.g. {code}BKXXXX",
        "banks": [f"{name} National Bank", f"{name} Commercial Bank", "Citibank International", "HSBC Global", "Standard Chartered"],
    })


def _convert(amount: float, from_ccy: str, to_ccy: str) -> float:
    if from_ccy == to_ccy:
        return amount
    return amount * get_fx_rate(from_ccy, to_ccy)


def _format_latency(seconds: float) -> str:
    if seconds < 60:
        return f"{int(round(seconds))} sec"
    if seconds < 3600:
        m = int(seconds // 60)
        s = int(round(seconds % 60))
        return f"{m}m {s}s" if s else f"{m}m"
    return f"{round(seconds / 3600, 1)} hrs"


def _build_provider_graph(
    code: str,
    src_country: dict,
    dst_country: dict,
    src_ccy: str,
    sender_bank: str = "",
    receiver_bank: str = "",
):
    scales = {
        "WISE": (1.0, 1.0),
        "REMITLY": (1.35, 1.8),
        "WESTERN_UNION": (1.70, 2.6),
        "SWIFT": (2.50, 90.0),
    }
    c_mult, l_mult = scales[code]

    src_banks = get_country_banks(src_country)
    dst_banks = get_country_banks(dst_country)

    origin_label = sender_bank.strip() or src_banks["origin"]
    payout_label = receiver_bank.strip() or dst_banks["payout"]

    interm_map = {
        "WISE": (f"{src_banks['intermediary']}", "Wise Partner Intermediary"),
        "REMITLY": (f"{src_banks['intermediary']}", "Remitly Partner Intermediary"),
        "WESTERN_UNION": (f"{src_banks['intermediary']}", "WU Tie-Up Intermediary"),
        "SWIFT": (f"{src_banks['intermediary']}", "Correspondent Intermediary"),
    }
    interm_label, interm_sub = interm_map[code]

    hub_labels = {
        "WISE": ("WISE", "Wise FX Pool", "Mid-Market FX"),
        "REMITLY": ("RMT", "Remitly Hub", "Express Rail"),
        "WESTERN_UNION": ("WU", "Western Union", "Global Hub"),
        "SWIFT": ("SWF", "SWIFT Network", "Correspondent Msg"),
    }
    h_code, h_label, h_sub = hub_labels[code]

    nodes = {
        "SENDER":   {"id": "SENDER",   "code": src_country["code"], "label": f"Sender ({src_country['code']})", "sub": src_country["name"], "x": 65,  "y": 235},
        "FROM":     {"id": "FROM",     "code": "ORIG",              "label": origin_label,                      "sub": "Sender Bank",       "x": 195, "y": 235},
        "ALT_GATE": {"id": "ALT_GATE", "code": "CARD",              "label": src_banks["alt_gate"],             "sub": "Greedy Trap Leg",   "x": 345, "y": 100},
        "FUND":     {"id": "FUND",     "code": "RAIL",              "label": src_banks["local_rail"],           "sub": "Low-Fee Inflow",    "x": 345, "y": 370},
        "INTERM":   {"id": "INTERM",   "code": "INTR",              "label": interm_label,                      "sub": interm_sub,          "x": 495, "y": 235},
        "HUB":      {"id": "HUB",      "code": h_code,              "label": h_label,                           "sub": h_sub,               "x": 640, "y": 235},
        "PART":     {"id": "PART",     "code": "DEST",              "label": payout_label,                      "sub": "Receiver Bank",     "x": 775, "y": 365},
        "CLR":      {"id": "CLR",      "code": "CLR",               "label": dst_banks["clearing"],             "sub": "Local Clearing",    "x": 865, "y": 235},
        "DEST":     {"id": "DEST",     "code": dst_country["code"], "label": f"Receiver ({dst_country['code']})", "sub": dst_country["name"], "x": 975, "y": 235},
    }

    raw_edges = [
        ("SENDER", "FROM", 30.0, 6.0),
        # Greedy trap branch (cheap leg 1, expensive leg 2)
        ("FROM", "ALT_GATE", 25.0, 7.0),
        ("ALT_GATE", "INTERM", 210.0, 42.0),
        # Dijkstra optimal inflow branch into Sender's Intermediary Bank
        ("FROM", "FUND", 45.0, 10.0),
        ("FUND", "INTERM", 55.0, 11.0),
        # Intermediary bank tie-up to foreign institution / provider hub
        ("INTERM", "HUB", 40.0, 8.0),
        # BFS shortcut (skips receiver bank partner -> fewer hops, higher fee & latency)
        ("HUB", "CLR", 195.0, 45.0),
        # Dijkstra optimal payout branch via Receiver Bank
        ("HUB", "PART", 55.0, 11.0),
        ("PART", "CLR", 65.0, 12.0),
        ("CLR", "DEST", 35.0, 8.0),
    ]

    edges = []
    adj = {nid: [] for nid in nodes}
    for u, v, t_inr, lat_s in raw_edges:
        tariff_inr = round(t_inr * c_mult, 2)
        tariff_src = round(_convert(tariff_inr, "INR", src_ccy), 2)
        latency_sec = round(lat_s * l_mult, 1)
        edges.append({
            "from": u,
            "to": v,
            "tariff_inr": tariff_inr,
            "tariff_src": tariff_src,
            "latency_sec": latency_sec,
            "latency_str": _format_latency(latency_sec),
        })
        adj[u].append((v, tariff_src, tariff_inr, latency_sec))

    return nodes, edges, adj, interm_label


def _edge_cost(tariff_src: float, latency_sec: float, objective: str) -> float:
    obj = (objective or "balanced").strip().lower()
    if obj == "hops":
        return 1.0
    if obj == "tariff":
        return tariff_src
    if obj == "latency":
        return latency_sec
    return (0.55 * tariff_src) + (0.04 * latency_sec) + 0.05


def _summarize(name: str, path: list[str], adj: dict, nodes: dict) -> dict:
    t_src = 0.0
    t_inr = 0.0
    lat = 0.0
    for i in range(len(path) - 1):
        u, v = path[i], path[i + 1]
        for nxt, ts, ti, ls in adj.get(u, []):
            if nxt == v:
                t_src += ts
                t_inr += ti
                lat += ls
                break

    labels = [nodes[n]["label"] for n in path]
    return {
        "algorithm": name,
        "path": path,
        "path_display": " → ".join(labels),
        "total_tariff_src": round(t_src, 2),
        "total_tariff_inr": round(t_inr, 2),
        "total_latency_sec": round(lat, 1),
        "total_latency_min": round(lat / 60.0, 2),
        "latency_display": _format_latency(lat),
        "hops": max(0, len(path) - 1),
        "success": bool(path),
    }


def _dijkstra(adj: dict, start: str, goal: str, objective: str) -> list[str]:
    pq = [(0.0, start, [start])]
    best = {start: 0.0}
    while pq:
        score, node, path = heapq.heappop(pq)
        if node == goal:
            return path
        if score > best.get(node, float("inf")):
            continue
        for nxt, ts, _, ls in adj.get(node, []):
            ns = score + _edge_cost(ts, ls, objective)
            if ns < best.get(nxt, float("inf")):
                best[nxt] = ns
                heapq.heappush(pq, (ns, nxt, path + [nxt]))
    return []


def _greedy(adj: dict, start: str, goal: str, objective: str) -> list[str]:
    cur = start
    path = [cur]
    visited = {cur}
    while cur != goal:
        cands = [e for e in adj.get(cur, []) if e[0] not in visited]
        if not cands:
            return []
        nxt = min(cands, key=lambda e: _edge_cost(e[1], e[3], objective))[0]
        path.append(nxt)
        visited.add(nxt)
        cur = nxt
    return path


def _bfs(adj: dict, start: str, goal: str) -> list[str]:
    q = deque([(start, [start])])
    visited = {start}
    while q:
        node, path = q.popleft()
        if node == goal:
            return path
        for nxt, _, _, _ in adj.get(node, []):
            if nxt not in visited:
                visited.add(nxt)
                q.append((nxt, path + [nxt]))
    return []


def compute_international_routes(form, custom_weights: dict | None = None) -> dict:
    src_code = (form.get("src_country") or "IN").upper()
    dst_code = (form.get("dst_country") or "US").upper()
    selected_provider = (form.get("provider") or "WISE").upper()
    if selected_provider == "TRADITIONAL":
        selected_provider = "SWIFT"
    objective = (form.get("objective", "balanced") or "balanced").lower()
    if objective not in OBJECTIVE_WEIGHTS:
        objective = "balanced"

    try:
        amount = float(form.get("amount", 50000))
    except (TypeError, ValueError):
        amount = 50000.0

    src_country = COUNTRY_MAP.get(src_code, {
        "code": src_code, "name": src_code, "currency": form.get("src_currency", "INR"), "flag": "🌐",
    })
    dst_country = COUNTRY_MAP.get(dst_code, {
        "code": dst_code, "name": dst_code, "currency": form.get("dst_currency", "USD"), "flag": "🌐",
    })
    src_ccy = (form.get("src_currency") or src_country["currency"]).upper()
    dst_ccy = (form.get("dst_currency") or dst_country["currency"]).upper()
    weights = custom_weights or OBJECTIVE_WEIGHTS[objective]

    sender_bank = form.get("sender_bank", "")
    receiver_bank = form.get("receiver_bank", "")

    if selected_provider not in PROVIDERS:
        selected_provider = "WISE"

    providers_out = {}
    all_algos_flat = []

    for code, meta in PROVIDERS.items():
        nodes, edges, adj, interm_label = _build_provider_graph(
            code, src_country, dst_country, src_ccy, sender_bank, receiver_bank
        )

        d_path = _dijkstra(adj, "SENDER", "DEST", objective)
        g_path = _greedy(adj, "SENDER", "DEST", objective)
        b_path = _bfs(adj, "SENDER", "DEST")

        algos = {
            "dijkstra": _summarize("Dijkstra (Global Optimal)", d_path, adj, nodes),
            "greedy": _summarize("Greedy (Local-First)", g_path, adj, nodes),
            "bfs": _summarize("BFS (Min-Hop Queue)", b_path, adj, nodes),
        }
        all_algos_flat.extend(algos.values())

        mid_fx = _convert(1.0, src_ccy, dst_ccy)
        fx_rate = round(mid_fx * (1.0 - meta["fx_spread"]), 4)
        sender_fee_src = algos["dijkstra"]["total_tariff_src"]
        net_src = max(0.0, amount - sender_fee_src)

        providers_out[code] = {
            "provider_name": meta["name"],
            "category": meta["category"],
            "architecture": meta["architecture"],
            "intermediary_bank": interm_label,
            "supported": meta["supported"],
            "availability_note": meta["availability_note"],
            "swift_standard": form.get("swift_standard") or meta["swift_standard"],
            "charge_bearer": form.get("charge_bearer") or meta["charge_bearer"],
            "fx_rate": fx_rate,
            "sender_fee_src": sender_fee_src,
            "estimated_recipient_amount": round(net_src * fx_rate, 2),
            "nodes": nodes,
            "edges": edges,
            "algorithms": algos,
        }

    max_t = max(a["total_tariff_src"] for a in all_algos_flat) or 1.0
    max_l = max(a["total_latency_sec"] for a in all_algos_flat) or 1.0
    max_h = max(a["hops"] for a in all_algos_flat) or 1.0

    for p in providers_out.values():
        for a in p["algorithms"].values():
            a["weighted_score"] = round(
                weights.get("tariff", 0.45) * (a["total_tariff_src"] / max_t)
                + weights.get("latency", 0.40) * (a["total_latency_sec"] / max_l)
                + weights.get("hops", 0.15) * (a["hops"] / max_h),
                4,
            )
        p["weighted_score"] = p["algorithms"]["dijkstra"]["weighted_score"]

    providers_out["TRADITIONAL"] = providers_out["SWIFT"]

    plist = [providers_out[k] for k in ("WISE", "REMITLY", "WESTERN_UNION", "SWIFT")]
    cheapest = min(plist, key=lambda p: p["algorithms"]["dijkstra"]["total_tariff_src"])["provider_name"]
    fastest = min(plist, key=lambda p: p["algorithms"]["dijkstra"]["total_latency_sec"])["provider_name"]
    min_hops = min(plist, key=lambda p: p["algorithms"]["dijkstra"]["hops"])["provider_name"]
    best_overall = min(plist, key=lambda p: p["weighted_score"])["provider_name"]

    sel_data = providers_out[selected_provider]
    best_algo = min(sel_data["algorithms"].values(), key=lambda a: a["weighted_score"])["algorithm"]

    return {
        "provider_data": sel_data,
        "providers": providers_out,
        "run": {
            "src_country": src_country,
            "dst_country": dst_country,
            "src_currency": src_ccy,
            "dst_currency": dst_ccy,
            "amount": round(amount, 2),
            "objective": objective,
            "weights": weights,
            "selected_provider": selected_provider,
        },
        "summary": {
            "cheapest": cheapest,
            "fastest": fastest,
            "min_hops": min_hops,
            "best_overall": best_overall,
            "best_algorithm": best_algo,
        },
    }


class CrossBorderNetworkGraph:
    def __init__(
        self,
        src_code: str,
        dst_code: str,
        amount: float,
        src_currency: str,
        dst_currency: str,
        objective: str = "balanced",
        weights: dict | None = None,
        swift_standard: str = "ISO20022",
        charge_bearer: str = "SHA",
        sender_bank: str = "",
        receiver_bank: str = "",
    ):
        self.form_data = {
            "src_country": src_code,
            "dst_country": dst_code,
            "amount": amount,
            "src_currency": src_currency,
            "dst_currency": dst_currency,
            "objective": objective,
            "swift_standard": swift_standard,
            "charge_bearer": charge_bearer,
            "sender_bank": sender_bank,
            "receiver_bank": receiver_bank,
        }
        self.weights = weights

    def evaluate_all_providers(self) -> dict:
        return compute_international_routes(self.form_data, custom_weights=self.weights)["providers"]
