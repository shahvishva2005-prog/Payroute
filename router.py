import heapq
import time
from collections import deque
from database import get_connection


class PaymentNetworkGraph:
    def __init__(self):
        self.adj = {}

    def add_edge(self, u, v, channel, cost, latency):
        key = (u, channel)
        if key not in self.adj:
            self.adj[key] = []
        self.adj[key].append({
            "to": v,
            "cost": float(cost),
            "latency": float(latency)
        })

    def _get_direct_edge(self, u, v, channel):
        for e in self.adj.get((u, channel), []):
            if e["to"] == v:
                return e
        return None

    def _calc_path_metrics(self, path, channel):
        total_cost = 0.0
        total_lat = 0.0
        for i in range(len(path) - 1):
            u, v = path[i], path[i + 1]
            e = self._get_direct_edge(u, v, channel)
            if e:
                total_cost += e["cost"]
                total_lat += e["latency"]
            else:
                total_cost += 0.50
                total_lat += 20.0
        return round(total_cost, 2), round(total_lat, 1)

    def _format_channel_label(self, channel):
        if channel == "Card":
            return "RuPay Debit"
        if channel == "Netbanking":
            return "NEFT / NetBanking"
        return channel

    def _get_switch_node(self, channel):
        if channel == "Card":
            return "Card_Switch_Rail"
        if channel == "Netbanking":
            return "RBI_NEFT_Grid"
        return "NPCI_Switch_Rail"

    def _edge_weight(self, edge: dict, objective: str = "balanced", weights: dict = None) -> float:
        w = weights or {"tariff": 0.45, "latency": 0.40, "hops": 0.15}
        if objective == "tariff":
            return edge["cost"]
        if objective == "latency":
            return edge["latency"]
        if objective == "hops":
            return 1.0
        # Balanced normalization across typical domestic edge scales (~₹0.25 tariff, ~10ms latency)
        norm_t = edge["cost"] / 0.25
        norm_l = edge["latency"] / 10.0
        return w["tariff"] * norm_t + w["latency"] * norm_l + w["hops"] * 0.5

    def _dijkstra_leg(self, start, end, channel, forbidden_nodes, objective="balanced", weights=None):
        if start == end:
            return [start], 0.0, 0.0, 1

        pq = [(0.0, start, [start])]
        best = {start: 0.0}
        visited = 0

        while pq:
            score, u, path = heapq.heappop(pq)
            visited += 1
            if u == end:
                c, l = self._calc_path_metrics(path, channel)
                return path, c, l, visited

            if score > best.get(u, float("inf")):
                continue

            for edge in self.adj.get((u, channel), []):
                v = edge["to"]
                if v not in path and (v == end or v not in forbidden_nodes):
                    ns = score + self._edge_weight(edge, objective, weights)
                    if ns < best.get(v, float("inf")):
                        best[v] = ns
                        heapq.heappush(pq, (ns, v, path + [v]))

        fallback = [start, end]
        c, l = self._calc_path_metrics(fallback, channel)
        return fallback, c, l, visited

    def _greedy_leg(self, start, end, channel, forbidden_nodes, objective="balanced", weights=None):
        if start == end:
            return [start], 1

        path = [start]
        curr = start
        visited = 1
        while curr != end:
            candidates = [
                e for e in self.adj.get((curr, channel), [])
                if e["to"] not in path and (e["to"] == end or e["to"] not in forbidden_nodes)
            ]
            if not candidates:
                path.append(end)
                break
            cheapest = min(candidates, key=lambda x: self._edge_weight(x, objective, weights))
            curr = cheapest["to"]
            path.append(curr)
            visited += 1
        return path, visited

    def _bfs_leg(self, start, end, channel, forbidden_nodes):
        if start == end:
            return [start], 1

        queue = deque([(start, [start])])
        seen = {start}
        visited = 0

        while queue:
            u, path = queue.popleft()
            visited += 1
            if u == end:
                return path, visited

            for edge in self.adj.get((u, channel), []):
                v = edge["to"]
                if v not in seen and (v == end or v not in forbidden_nodes):
                    seen.add(v)
                    queue.append((v, path + [v]))

        return [start, end], visited

    def evaluate_domestic_all(self, payer_bank, escrow_bank, channel="UPI", objective="balanced", weights=None):
        w = weights or {"tariff": 0.45, "latency": 0.40, "hops": 0.15}
        label = self._format_channel_label(channel)
        switch_node = self._get_switch_node(channel)
        milestones = ["Customer", "Razorpay_Gateway", payer_bank, switch_node, escrow_bank, "Merchant"]
        milestone_set = set(milestones)

        # 1. Dijkstra
        t0 = time.perf_counter()
        d_path = [milestones[0]]
        d_visited = 0
        for i in range(len(milestones) - 1):
            u, v = milestones[i], milestones[i + 1]
            if u == switch_node:
                leg, vis = [u, v], 1
            else:
                forbidden = (milestone_set | set(d_path)) - {u, v}
                leg, _, _, vis = self._dijkstra_leg(u, v, channel, forbidden, objective, w)
            d_path.extend(leg[1:])
            d_visited += vis
        d_us = round((time.perf_counter() - t0) * 1_000_000, 2)
        d_cost, d_lat = self._calc_path_metrics(d_path, channel)

        # 2. Greedy (Local-First without global lookahead)
        t1 = time.perf_counter()
        g_prefix = ["Customer", "Razorpay_Gateway", payer_bank]
        forbidden_g1 = {"Customer", "Razorpay_Gateway", escrow_bank, "Merchant"}
        g_leg1, g_v1 = self._greedy_leg(payer_bank, switch_node, channel, forbidden_g1, objective, w)
        forbidden_g2 = set(g_prefix) | set(g_leg1)
        g_leg2, g_v2 = self._greedy_leg(escrow_bank, "Merchant", channel, forbidden_g2, objective, w)
        g_path = g_prefix + g_leg1[1:] + [escrow_bank] + g_leg2[1:]
        g_us = round((time.perf_counter() - t1) * 1_000_000, 2)
        g_cost, g_lat = self._calc_path_metrics(g_path, channel)

        # 3. BFS (Minimum-Hop Queue)
        t2 = time.perf_counter()
        b_path = [milestones[0]]
        b_visited = 0
        for i in range(len(milestones) - 1):
            u, v = milestones[i], milestones[i + 1]
            if u == switch_node:
                leg, vis = [u, v], 1
            else:
                forbidden = (milestone_set | set(b_path)) - {u, v}
                leg, vis = self._bfs_leg(u, v, channel, forbidden)
            b_path.extend(leg[1:])
            b_visited += vis
        b_us = round((time.perf_counter() - t2) * 1_000_000, 2)
        b_cost, b_lat = self._calc_path_metrics(b_path, channel)

        results = {
            "dijkstra": {
                "algorithm": f"Dijkstra ({label} Optimal)",
                "path": d_path,
                "path_display": " ➔ ".join(d_path),
                "total_cost": d_cost,
                "total_latency": d_lat,
                "hops": len(d_path) - 1,
                "exec_time_us": d_us,
                "visited_nodes": d_visited,
                "complexity": "O((V + E) log V) / O(V)",
            },
            "greedy": {
                "algorithm": f"Greedy ({label} Local-First)",
                "path": g_path,
                "path_display": " ➔ ".join(g_path),
                "total_cost": g_cost,
                "total_latency": g_lat,
                "hops": len(g_path) - 1,
                "exec_time_us": g_us,
                "visited_nodes": g_v1 + g_v2,
                "complexity": "O(V · d_out) / O(V)",
            },
            "bfs": {
                "algorithm": f"BFS ({label} Min-Hop Queue)",
                "path": b_path,
                "path_display": " ➔ ".join(b_path),
                "total_cost": b_cost,
                "total_latency": b_lat,
                "hops": len(b_path) - 1,
                "exec_time_us": b_us,
                "visited_nodes": b_visited,
                "complexity": "O(V + E) / O(V)",
            },
        }

        max_c = max((r["total_cost"] for r in results.values()), default=1.0) or 1.0
        max_l = max((r["total_latency"] for r in results.values()), default=1.0) or 1.0
        max_h = max((r["hops"] for r in results.values()), default=1) or 1

        for r in results.values():
            score = (
                w["tariff"] * (r["total_cost"] / max_c)
                + w["latency"] * (r["total_latency"] / max_l)
                + w["hops"] * (r["hops"] / max_h)
            )
            r["weighted_score"] = round(score, 4)

        return results

    # Backward-compatible helpers
    def dijkstra_domestic(self, payer_bank, escrow_bank, channel="UPI"):
        return self.evaluate_domestic_all(payer_bank, escrow_bank, channel)["dijkstra"]

    def greedy_domestic(self, payer_bank, escrow_bank, channel="UPI"):
        return self.evaluate_domestic_all(payer_bank, escrow_bank, channel)["greedy"]

    def bfs_domestic(self, payer_bank, escrow_bank, channel="UPI"):
        return self.evaluate_domestic_all(payer_bank, escrow_bank, channel)["bfs"]


def load_network_from_db():
    net = PaymentNetworkGraph()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT source_node, target_node, payment_channel, cost_inr, latency_ms FROM routing_edges")
    for r in cursor.fetchall():
        net.add_edge(r["source_node"], r["target_node"], r["payment_channel"], r["cost_inr"], r["latency_ms"])
    conn.close()
    return net