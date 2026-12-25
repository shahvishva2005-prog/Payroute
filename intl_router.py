import heapq
import time
from collections import deque
from countries_data import (
    COUNTRY_MAP,
    PROVIDER_MATRIX,
    get_country_rail,
    get_fx_rate,
    check_provider_corridor,
)


def format_latency_human(minutes: float) -> str:
    if abs(minutes - 1.0) < 0.05:
        return "60 sec (1 min)"
    if minutes < 1.0:
        return f"{int(round(minutes * 60))} sec"
    if minutes >= 60:
        hrs = minutes / 60.0
        return f"{hrs:.1f} hrs" if hrs % 1 else f"{int(hrs)} hrs"
    return f"{int(round(minutes))} min"


class CrossBorderNetworkGraph:
    """
    Directed weighted multi-hop graph builder for Cross-Border Payment Routing.
    All algorithms traverse strictly along connected graph edges without direct jumps.
    """

    def __init__(
        self,
        src_code: str,
        dst_code: str,
        amount: float,
        src_currency: str,
        dst_currency: str,
        objective: str = "balanced",
        weights: dict = None,
        swift_standard: str = "ISO20022",
        charge_bearer: str = "SHA",
    ):
        self.src_code = src_code.upper()
        self.dst_code = dst_code.upper()
        self.src_country = COUNTRY_MAP.get(self.src_code, {"name": self.src_code, "currency": src_currency, "flag": "🌐"})
        self.dst_country = COUNTRY_MAP.get(self.dst_code, {"name": self.dst_code, "currency": dst_currency, "flag": "🌐"})
        self.amount = float(amount)
        self.src_currency = src_currency.upper()
        self.dst_currency = dst_currency.upper()
        self.objective = objective.lower()
        self.weights = weights or {"tariff": 0.45, "latency": 0.40, "hops": 0.15}
        self.swift_standard = (swift_standard or "ISO20022").upper()
        self.charge_bearer = (charge_bearer or "SHA").upper()

        self.src_rail = get_country_rail(self.src_code)
        self.dst_rail = get_country_rail(self.dst_code)
        self.fx_rate = get_fx_rate(self.src_currency, self.dst_currency)

        inr_per_src = 1.0 / get_fx_rate("INR", self.src_currency) if self.src_currency != "INR" else 1.0
        self.amount_inr = self.amount * inr_per_src
        self.scale = max(0.35, self.amount_inr / 50000.0)

    def _build_provider_graph(self, provider_code: str):
        nodes = {}
        edges = []

        def add_node(nid, label, sub, code, x, y, category="network"):
            nodes[nid] = {
                "id": nid, "label": label, "sub": sub,
                "code": code, "x": x, "y": y, "category": category
            }

        def add_edge(u, v, tariff_inr, latency_min, channel_note=""):
            edges.append({
                "from": u,
                "to": v,
                "tariff": round(float(tariff_inr), 2),
                "latency": round(float(latency_min), 2),
                "note": channel_note,
            })

        s_flag = self.src_country["flag"]
        d_flag = self.dst_country["flag"]
        s_name = self.src_country["name"]
        d_name = self.dst_country["name"]

        add_node("SENDER", f"{s_flag} {s_name}", "Sender Origin", self.src_code, 60, 245, "endpoint")
        add_node("RECEIVER", f"{d_flag} {d_name}", "Beneficiary", self.dst_code, 860, 245, "endpoint")

        s = self.scale

        if provider_code == "TRADITIONAL":
            msg_label = "ISO 20022 pacs.008" if self.swift_standard == "ISO20022" else "SWIFT MT103 Wire"
            lat_f = 1.0 if (self.src_code == "IN" and self.dst_code == "US") else 0.85

            add_node("ORIGIN_BANK", self.src_rail["bank"], "Origin Remitting Bank", "OBK", 165, 245, "bank")
            add_node("FX_DESK", "Spot FX & AML Desk", f"{self.src_currency}->{self.dst_currency}", "FX", 275, 130, "fx")
            add_node("ALT_CORR_CITI", "Citibank NA", "Alt Nostro Agent", "CITI", 275, 365, "swift")
            add_node("SWIFT_GATE", "SWIFT FIN / GPI", msg_label, "SWIFT", 400, 245, "swift")
            add_node("CORR_JPM", "JPMorgan Chase NY", "USD Clearing Nostro", "JPM", 525, 125, "swift")
            add_node("CORR_DEUT", "Deutsche Bank AG", "EUR/Global Hub", "DBK", 525, 375, "swift")
            add_node("CORR_BARC", "Barclays", "Intermediary Vostro", "BARC", 615, 245, "swift")
            add_node("DEST_CLEARING", self.dst_rail["short"], self.dst_rail["primary"], "CLR", 705, 145, "rail")
            add_node("DEST_BANK", self.dst_rail["bank"], "Beneficiary Bank", "BBK", 775, 245, "bank")

            # Primary 8-hop Dijkstra Optimal SWIFT route (INR 200 * s, capped at 2880 min = 48 hrs)
            add_edge("SENDER", "ORIGIN_BANK", 20 * s, 60 * lat_f, "Remitter Debit")
            add_edge("ORIGIN_BANK", "FX_DESK", 35 * s, 180 * lat_f, "Treasury FX Spot")
            add_edge("FX_DESK", "SWIFT_GATE", 25 * s, 240 * lat_f, msg_label)
            add_edge("SWIFT_GATE", "CORR_JPM", 40 * s, 960 * lat_f, "Nostro Leg 1")
            add_edge("CORR_JPM", "CORR_BARC", 30 * s, 720 * lat_f, "Correspondent Leg 2")
            add_edge("CORR_BARC", "DEST_CLEARING", 25 * s, 480 * lat_f, self.dst_rail["short"])
            add_edge("DEST_CLEARING", "DEST_BANK", 15 * s, 180 * lat_f, "Domestic Credit")
            add_edge("DEST_BANK", "RECEIVER", 10 * s, 60 * lat_f, "Account Settlement")

            # Greedy Local-First branch via Citibank NA -> Deutsche Bank AG -> Barclays (capped at 48 hrs total)
            add_edge("ORIGIN_BANK", "ALT_CORR_CITI", 15 * s, 300 * lat_f, "Direct Nostro Pull")
            add_edge("ALT_CORR_CITI", "CORR_DEUT", 75 * s, 780 * lat_f, "Cross-Currency Vostro")
            add_edge("CORR_DEUT", "CORR_BARC", 65 * s, 720 * lat_f, "Inter-Bank Clearing")

            # BFS fewer-hop branch via SWIFT_GATE -> CORR_BARC -> DEST_CLEARING -> DEST_BANK (no direct jump)
            add_edge("SWIFT_GATE", "CORR_BARC", 135 * s, 900 * lat_f, "Direct Vostro Routing")

        elif provider_code == "WISE":
            add_node("ORIGIN_BANK", self.src_rail["bank"], "Origin Funding Bank", "OBK", 175, 245, "bank")
            add_node("LOCAL_COLL", self.src_rail["short"], self.src_rail["primary"], "COLL", 285, 165, "rail")
            add_node("ALT_CARD_RAIL", "Local Debit Rail", "Instant Pull", "PULL", 285, 355, "rail")
            add_node("WISE_HUB", "Wise Liquidity Pool", "Mid-Market FX + AML", "WISE", 435, 245, "provider")
            add_node("PAYOUT_PARTNER", "Wise Payout Partner", "Regional Treasury", "PAY", 575, 165, "partner")
            add_node("LOCAL_PAYOUT", self.dst_rail["short"], self.dst_rail["primary"], "OUT", 690, 245, "rail")
            add_node("DEST_BANK", self.dst_rail["bank"], "Receiving Bank", "DBK", 775, 245, "bank")

            # Primary 7-hop Wise route: sum of latency = 1.00 min = 60 seconds
            add_edge("SENDER", "ORIGIN_BANK", 30 * s, 0.10, "Funding Initiation")
            add_edge("ORIGIN_BANK", "LOCAL_COLL", 45 * s, 0.15, self.src_rail["short"])
            add_edge("LOCAL_COLL", "WISE_HUB", 95 * s, 0.20, "Wise Local Collection")
            add_edge("WISE_HUB", "PAYOUT_PARTNER", 85 * s, 0.20, "FX Conversion + AML")
            add_edge("PAYOUT_PARTNER", "LOCAL_PAYOUT", 50 * s, 0.15, self.dst_rail["short"])
            add_edge("LOCAL_PAYOUT", "DEST_BANK", 30 * s, 0.10, "Local Clearing")
            add_edge("DEST_BANK", "RECEIVER", 15 * s, 0.10, "Account Credit")

            # Greedy Local-First branch via Card Rail (no direct jump)
            add_edge("ORIGIN_BANK", "ALT_CARD_RAIL", 25 * s, 0.25, "Card Pull")
            add_edge("ALT_CARD_RAIL", "WISE_HUB", 160 * s, 0.35, "Interchange Pull")

            # BFS fewer-hop branch via WISE_HUB -> LOCAL_PAYOUT -> DEST_BANK (no direct jump)
            add_edge("WISE_HUB", "LOCAL_PAYOUT", 190 * s, 0.35, "Direct Rail Clearing")

        elif provider_code == "REMITLY":
            add_node("ORIGIN_BANK", self.src_rail["bank"], "Origin Funding Bank", "OBK", 180, 245, "bank")
            add_node("LOCAL_COLL", self.src_rail["short"], self.src_rail["primary"], "COLL", 315, 155, "rail")
            add_node("ALT_GATE", "Remitly Express Pull", "Instant Debit", "FAST", 315, 355, "rail")
            add_node("REMITLY_HUB", "Remitly FX & Compliance", "KYC / Sanctions / FX", "RMT", 480, 245, "provider")
            add_node("PAYOUT_RAIL", self.dst_rail["short"], f"Payout via {self.dst_rail['short']}", "PAY", 640, 245, "rail")
            add_node("DEST_BANK", self.dst_rail["bank"], "Receiving Bank", "DBK", 760, 245, "bank")

            add_edge("SENDER", "ORIGIN_BANK", 35 * s, 0.5, "Funding Auth")
            add_edge("ORIGIN_BANK", "LOCAL_COLL", 60 * s, 0.8, self.src_rail["short"])
            add_edge("LOCAL_COLL", "REMITLY_HUB", 135 * s, 1.0, "Collection Clearing")
            add_edge("REMITLY_HUB", "PAYOUT_RAIL", 105 * s, 1.0, f"FX + {self.dst_rail['short']}")
            add_edge("PAYOUT_RAIL", "DEST_BANK", 45 * s, 0.5, "Instant Settlement")
            add_edge("DEST_BANK", "RECEIVER", 20 * s, 0.2, "Beneficiary Credit")

            add_edge("ORIGIN_BANK", "ALT_GATE", 40 * s, 1.2, "Alt Pull")
            add_edge("ALT_GATE", "REMITLY_HUB", 195 * s, 1.8, "Express Fee")

        else:
            add_node("ORIGIN_BANK", self.src_rail["bank"], "Origin Funding Bank", "OBK", 175, 245, "bank")
            add_node("LOCAL_COLL", self.src_rail["short"], self.src_rail["primary"], "COLL", 285, 155, "rail")
            add_node("ALT_AGENT", "WU Digital Partner", "Alt Collection", "AGT", 285, 355, "partner")
            add_node("WU_HUB", "Western Union Core", "Global FX & Compliance", "WU", 435, 245, "provider")
            add_node("PAYOUT_PARTNER", "WU Payout Network", "Country Payout Hub", "PAY", 575, 155, "partner")
            add_node("LOCAL_PAYOUT", self.dst_rail["short"], self.dst_rail["primary"], "OUT", 690, 245, "rail")
            add_node("DEST_BANK", self.dst_rail["bank"], "Receiving Bank", "DBK", 775, 245, "bank")

            add_edge("SENDER", "ORIGIN_BANK", 40 * s, 0.8, "Sender Debit")
            add_edge("ORIGIN_BANK", "LOCAL_COLL", 65 * s, 1.2, self.src_rail["short"])
            add_edge("LOCAL_COLL", "WU_HUB", 120 * s, 1.2, "WU Collection")
            add_edge("WU_HUB", "PAYOUT_PARTNER", 110 * s, 1.2, "FX & Compliance")
            add_edge("PAYOUT_PARTNER", "LOCAL_PAYOUT", 60 * s, 0.8, self.dst_rail["short"])
            add_edge("LOCAL_PAYOUT", "DEST_BANK", 35 * s, 0.5, "Clearing Credit")
            add_edge("DEST_BANK", "RECEIVER", 20 * s, 0.3, "Final Payout")

            add_edge("ORIGIN_BANK", "ALT_AGENT", 45 * s, 2.0, "Partner Pull")
            add_edge("ALT_AGENT", "WU_HUB", 190 * s, 2.5, "Partner Clearing")
            add_edge("WU_HUB", "LOCAL_PAYOUT", 210 * s, 2.2, "Direct Rail Clearing")

        adj = {nid: [] for nid in nodes}
        for e in edges:
            adj[e["from"]].append(e)

        return nodes, edges, adj

    def _edge_objective_cost(self, edge: dict) -> float:
        if self.objective == "tariff":
            return edge["tariff"]
        if self.objective == "latency":
            return edge["latency"]
        if self.objective == "hops":
            return 1.0
        norm_t = edge["tariff"] / max(1.0, 120.0 * self.scale)
        norm_l = edge["latency"] / 1800.0
        return (
            self.weights["tariff"] * norm_t
            + self.weights["latency"] * norm_l
            + self.weights["hops"] * 0.15
        )

    def _summarize_path(self, path: list, adj: dict, exec_us: float, visited_count: int, algo_name: str, complexity: dict, provider_code: str = "") -> dict:
        if not path or len(path) < 2 or path[-1] != "RECEIVER":
            return {
                "algorithm": algo_name,
                "success": False,
                "path": path or [],
                "path_labels": [],
                "path_display": "No valid route found",
                "total_tariff_inr": 0.0,
                "total_latency_min": 0.0,
                "latency_display": "N/A",
                "hops": 0,
                "exec_time_us": round(exec_us, 2),
                "visited_nodes": visited_count,
                "time_complexity": complexity["time"],
                "space_complexity": complexity["space"],
            }

        total_tariff = 0.0
        total_latency = 0.0
        for i in range(len(path) - 1):
            u, v = path[i], path[i + 1]
            edge = next((e for e in adj.get(u, []) if e["to"] == v), None)
            if edge:
                total_tariff += edge["tariff"]
                total_latency += edge["latency"]

        # Enforce maximum cap of 48 hours (2880 minutes) for Traditional SWIFT / Barclays paths
        if provider_code == "TRADITIONAL" and total_latency > 2880.0:
            total_latency = 2880.0

        return {
            "algorithm": algo_name,
            "success": True,
            "path": path,
            "path_display": " ➔ ".join(path),
            "total_tariff_inr": round(total_tariff, 2),
            "total_latency_min": round(total_latency, 2),
            "latency_display": format_latency_human(total_latency),
            "hops": len(path) - 1,
            "exec_time_us": round(exec_us, 2),
            "visited_nodes": visited_count,
            "time_complexity": complexity["time"],
            "space_complexity": complexity["space"],
        }

    def run_dijkstra(self, adj: dict, provider_code: str = "") -> dict:
        t0 = time.perf_counter()
        pq = [(0.0, "SENDER", ["SENDER"])]
        best = {"SENDER": 0.0}
        visited = 0
        final_path = []

        while pq:
            cost, u, path = heapq.heappop(pq)
            visited += 1
            if u == "RECEIVER":
                final_path = path
                break
            if cost > best.get(u, float("inf")):
                continue
            for edge in adj.get(u, []):
                v = edge["to"]
                if v in path:
                    continue
                nc = cost + self._edge_objective_cost(edge)
                if nc < best.get(v, float("inf")):
                    best[v] = nc
                    heapq.heappush(pq, (nc, v, path + [v]))

        elapsed_us = (time.perf_counter() - t0) * 1_000_000
        return self._summarize_path(
            final_path, adj, elapsed_us, visited,
            "Dijkstra (Global Optimal)",
            {"time": "O((V + E) log V)", "space": "O(V)"},
            provider_code=provider_code,
        )

    def run_greedy(self, adj: dict, provider_code: str = "") -> dict:
        t0 = time.perf_counter()
        curr = "SENDER"
        path = ["SENDER"]
        visited = 1

        while curr != "RECEIVER":
            candidates = [e for e in adj.get(curr, []) if e["to"] not in path]
            if not candidates:
                path = []
                break
            nxt = min(candidates, key=self._edge_objective_cost)
            curr = nxt["to"]
            path.append(curr)
            visited += 1

        elapsed_us = (time.perf_counter() - t0) * 1_000_000
        return self._summarize_path(
            path, adj, elapsed_us, visited,
            "Greedy (Local-First)",
            {"time": "O(V · d_out)", "space": "O(V)"},
            provider_code=provider_code,
        )

    def run_bfs(self, adj: dict, provider_code: str = "") -> dict:
        t0 = time.perf_counter()
        queue = deque([("SENDER", ["SENDER"])])
        seen = {"SENDER"}
        visited = 0
        final_path = []

        while queue:
            u, path = queue.popleft()
            visited += 1
            if u == "RECEIVER":
                final_path = path
                break
            for edge in adj.get(u, []):
                v = edge["to"]
                if v not in seen:
                    seen.add(v)
                    queue.append((v, path + [v]))

        elapsed_us = (time.perf_counter() - t0) * 1_000_000
        return self._summarize_path(
            final_path, adj, elapsed_us, visited,
            "BFS (Min-Hop Queue)",
            {"time": "O(V + E)", "space": "O(V)"},
            provider_code=provider_code,
        )

    def evaluate_provider(self, provider_code: str) -> dict:
        prov = PROVIDER_MATRIX[provider_code]
        supported, reason = check_provider_corridor(provider_code, self.src_code, self.dst_code)
        nodes, edges, adj = self._build_provider_graph(provider_code)

        dijkstra_res = self.run_dijkstra(adj, provider_code=provider_code)
        greedy_res = self.run_greedy(adj, provider_code=provider_code)
        bfs_res = self.run_bfs(adj, provider_code=provider_code)

        for r in (dijkstra_res, greedy_res, bfs_res):
            r["path_labels"] = [nodes[nid]["label"] for nid in r["path"] if nid in nodes]
            r["path_display"] = " ➔ ".join(r["path_labels"]) if r["path_labels"] else r["path_display"]

        src_per_inr = get_fx_rate("INR", self.src_currency)
        for r in (dijkstra_res, greedy_res, bfs_res):
            r["total_tariff_src"] = round(r["total_tariff_inr"] * src_per_inr, 2)

        effective_fx = round(self.fx_rate * (1.0 - prov["fx_spread_pct"]), 6)

        dijk_tariff_src = dijkstra_res["total_tariff_src"]
        if provider_code == "TRADITIONAL":
            if self.charge_bearer == "OUR":
                sender_fee_src = round(dijk_tariff_src * 1.25, 2)
                recipient_net_src = self.amount
            elif self.charge_bearer == "BEN":
                sender_fee_src = 0.0
                recipient_net_src = max(0.0, self.amount - dijk_tariff_src)
            else:
                sender_fee_src = round(dijk_tariff_src * 0.50, 2)
                recipient_net_src = max(0.0, self.amount - (dijk_tariff_src - sender_fee_src))
        else:
            sender_fee_src = dijk_tariff_src
            recipient_net_src = self.amount

        estimated_recipient = round(recipient_net_src * effective_fx, 2)

        return {
            "provider_code": provider_code,
            "provider_name": prov["name"],
            "category": prov["category"],
            "architecture": prov["architecture"],
            "supported": supported,
            "availability_note": reason,
            "fx_rate": effective_fx,
            "sender_fee_src": sender_fee_src,
            "estimated_recipient_amount": estimated_recipient,
            "swift_standard": self.swift_standard if provider_code == "TRADITIONAL" else None,
            "charge_bearer": self.charge_bearer if provider_code == "TRADITIONAL" else "OUR",
            "nodes": nodes,
            "edges": [
                {
                    **e,
                    "tariff_src": round(e["tariff"] * src_per_inr, 2),
                    "latency_str": format_latency_human(e["latency"]),
                }
                for e in edges
            ],
            "algorithms": {
                "dijkstra": dijkstra_res,
                "greedy": greedy_res,
                "bfs": bfs_res,
            },
        }

    def evaluate_all_providers(self) -> dict:
        results = {}
        for code in ["WISE", "REMITLY", "WESTERN_UNION", "TRADITIONAL"]:
            results[code] = self.evaluate_provider(code)

        valid = [p for p in results.values() if p["supported"] and p["algorithms"]["dijkstra"]["success"]]
        max_t = max((p["algorithms"]["dijkstra"]["total_tariff_inr"] for p in valid), default=1.0) or 1.0
        max_l = max((p["algorithms"]["dijkstra"]["total_latency_min"] for p in valid), default=1.0) or 1.0
        max_h = max((p["algorithms"]["dijkstra"]["hops"] for p in valid), default=1) or 1

        for p in results.values():
            for algo_key, a in p["algorithms"].items():
                if a["success"]:
                    score = (
                        self.weights["tariff"] * (a["total_tariff_inr"] / max_t)
                        + self.weights["latency"] * (a["total_latency_min"] / max_l)
                        + self.weights["hops"] * (a["hops"] / max_h)
                    )
                    a["weighted_score"] = round(score, 4)
                else:
                    a["weighted_score"] = 999.0
            p["weighted_score"] = p["algorithms"]["dijkstra"]["weighted_score"]

        return results
