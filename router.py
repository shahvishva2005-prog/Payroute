import heapq
from collections import deque

BANK_NODES = [
    "SBI_Bank",
    "HDFC_Bank",
    "ICICI_Bank",
    "Kotak_Bank",
    "Axis_Bank",
    "Bank_of_Baroda",
    "PNB_Bank",
]

OBJECTIVE_WEIGHTS = {
    "balanced": {"tariff": 0.45, "latency": 0.40, "hops": 0.15},
    "tariff": {"tariff": 0.80, "latency": 0.15, "hops": 0.05},
    "latency": {"tariff": 0.15, "latency": 0.80, "hops": 0.05},
    "hops": {"tariff": 0.05, "latency": 0.05, "hops": 0.90},
}


def get_switch_node(mode: str) -> str:
    mode_norm = (mode or "UPI").strip().lower()
    if mode_norm == "card":
        return "Card_Switch_Rail"
    if mode_norm == "netbanking":
        return "RBI_NEFT_Grid"
    return "NPCI_Switch_Rail"


def _mode_scale(mode: str) -> tuple[float, float]:
    """Return (tariff_multiplier, latency_multiplier) per payment rail."""
    mode_norm = (mode or "UPI").strip().lower()
    if mode_norm == "card":
        return 1.65, 1.35
    if mode_norm == "netbanking":
        return 1.25, 1.80
    return 1.0, 1.0


def build_domestic_graph(payer_bank: str, escrow_bank: str, mode: str = "UPI"):
    """
    Builds a directed domestic payment graph with realistic trade-offs so that
    Dijkstra, Greedy, and BFS evaluate competing paths between payer_bank and
    the clearing switch.
    """
    switch_node = get_switch_node(mode)
    t_mult, l_mult = _mode_scale(mode)

    # Pick two distinct intermediary banks (not the payer or receiver)
    candidates = [b for b in BANK_NODES if b not in (payer_bank, escrow_bank)]
    optimal_hub = candidates[0]   # Used by Dijkstra (cheaper 2-leg path)
    greedy_trap = candidates[1]   # Used by Greedy (cheap leg 1, expensive leg 2)

    edges = {}  # (u, v) -> {"cost": float, "latency": float}

    def add_edge(u: str, v: str, cost: float, latency: float):
        edges[(u, v)] = {
            "cost": round(cost * t_mult, 2),
            "latency": round(latency * l_mult, 1),
        }

    # Entry leg: Customer -> Razorpay -> Payer Bank
    add_edge("Customer", "Razorpay_Gateway", 0.05, 5.0)
    add_edge("Razorpay_Gateway", payer_bank, 0.15, 7.0)

    # 1. Direct edge (5 hops total) -> BFS picks this; higher tariff & latency
    add_edge(payer_bank, switch_node, 0.95, 28.0)

    # 2. Optimal 2-hop intermediary path (6 hops total) -> Dijkstra picks this
    add_edge(payer_bank, optimal_hub, 0.22, 9.0)
    add_edge(optimal_hub, switch_node, 0.28, 10.0)   # Combined: 0.50, 19 ms

    # 3. Greedy trap 2-hop path (6 hops total) -> Cheap leg 1, expensive leg 2
    add_edge(payer_bank, greedy_trap, 0.08, 6.0)
    add_edge(greedy_trap, switch_node, 1.35, 36.0)   # Combined: 1.43, 42 ms

    # Additional background interbank links for richer alternate paths
    if len(candidates) >= 3:
        extra_hub = candidates[2]
        add_edge(payer_bank, extra_hub, 0.35, 14.0)
        add_edge(extra_hub, switch_node, 0.65, 20.0)
        add_edge(extra_hub, optimal_hub, 0.40, 12.0)

    # Exit leg: Switch -> Receiver Bank -> Merchant
    add_edge(switch_node, escrow_bank, 0.18, 8.0)
    add_edge(escrow_bank, "Merchant", 0.06, 5.0)

    # Build adjacency list + flat lookup dicts for the frontend canvas
    adj = {}
    edge_weights = {}
    edge_latencies = {}
    for (u, v), meta in edges.items():
        adj.setdefault(u, []).append((v, meta["cost"], meta["latency"]))
        adj.setdefault(v, [])
        key = f"{u}___{v}"
        edge_weights[key] = meta["cost"]
        edge_latencies[key] = meta["latency"]

    return adj, edge_weights, edge_latencies, switch_node


def _edge_objective_cost(cost: float, latency: float, objective: str) -> float:
    obj = (objective or "balanced").strip().lower()
    if obj == "hops":
        return 1.0
    if obj == "tariff":
        return cost
    if obj == "latency":
        return latency
    # Balanced: normalize fee & latency roughly to the same scale
    return (0.55 * cost) + (0.015 * latency) + 0.05


def _summarize_path(algorithm_name: str, path: list[str], adj: dict) -> dict:
    total_cost = 0.0
    total_latency = 0.0
    for i in range(len(path) - 1):
        u, v = path[i], path[i + 1]
        for nxt, c, lat in adj.get(u, []):
            if nxt == v:
                total_cost += c
                total_latency += lat
                break

    return {
        "algorithm": algorithm_name,
        "path": path,
        "path_display": " → ".join(path),
        "total_cost": round(total_cost, 2),
        "total_latency": round(total_latency, 1),
        "hops": max(0, len(path) - 1),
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
        for nxt, cost, lat in adj.get(node, []):
            new_score = score + _edge_objective_cost(cost, lat, objective)
            if new_score < best.get(nxt, float("inf")):
                best[nxt] = new_score
                heapq.heappush(pq, (new_score, nxt, path + [nxt]))
    return []


def _greedy(adj: dict, start: str, goal: str, objective: str) -> list[str]:
    current = start
    path = [current]
    visited = {current}
    while current != goal:
        candidates = [
            (nxt, cost, lat)
            for nxt, cost, lat in adj.get(current, [])
            if nxt not in visited
        ]
        if not candidates:
            return []
        nxt, _, _ = min(
            candidates,
            key=lambda e: _edge_objective_cost(e[1], e[2], objective),
        )
        path.append(nxt)
        visited.add(nxt)
        current = nxt
    return path


def _bfs(adj: dict, start: str, goal: str) -> list[str]:
    queue = deque([(start, [start])])
    visited = {start}
    while queue:
        node, path = queue.popleft()
        if node == goal:
            return path
        for nxt, _, _ in adj.get(node, []):
            if nxt not in visited:
                visited.add(nxt)
                queue.append((nxt, path + [nxt]))
    return []


def _attach_weighted_scores(results: list[dict], objective: str):
    w = OBJECTIVE_WEIGHTS.get((objective or "balanced").lower(), OBJECTIVE_WEIGHTS["balanced"])
    max_t = max((r["total_cost"] for r in results), default=1.0) or 1.0
    max_l = max((r["total_latency"] for r in results), default=1.0) or 1.0
    max_h = max((r["hops"] for r in results), default=1.0) or 1.0

    for r in results:
        norm_t = r["total_cost"] / max_t
        norm_l = r["total_latency"] / max_l
        norm_h = r["hops"] / max_h
        r["weighted_score"] = round(
            w["tariff"] * norm_t + w["latency"] * norm_l + w["hops"] * norm_h,
            4,
        )


def compute_domestic_routes(
    payer_bank: str,
    escrow_bank: str,
    mode: str = "UPI",
    objective: str = "balanced",
) -> dict:
    """
    Runs Dijkstra, Greedy, and BFS on the domestic graph and returns all data
    needed by templates/route_monitor.html.
    """
    adj, edge_weights, edge_latencies, switch_node = build_domestic_graph(
        payer_bank, escrow_bank, mode
    )
    rail_label = "RuPay" if mode.lower() == "card" else ("NEFT" if mode.lower() == "netbanking" else "UPI")

    dijkstra_path = _dijkstra(adj, "Customer", "Merchant", objective)
    greedy_path = _greedy(adj, "Customer", "Merchant", objective)
    bfs_path = _bfs(adj, "Customer", "Merchant")

    dijkstra_res = _summarize_path(f"Dijkstra ({rail_label} Optimal)", dijkstra_path, adj)
    greedy_res = _summarize_path(f"Greedy ({rail_label} Local-First)", greedy_path, adj)
    bfs_res = _summarize_path(f"BFS ({rail_label} Min-Hop Queue)", bfs_path, adj)

    _attach_weighted_scores([dijkstra_res, greedy_res, bfs_res], objective)

    return {
        "dijkstra": dijkstra_res,
        "greedy": greedy_res,
        "bfs": bfs_res,
        "edge_weights": edge_weights,
        "edge_latencies": edge_latencies,
        "switch_node": switch_node,
    }


class DomesticNetwork:
    def evaluate_domestic_all(
        self,
        payer_bank: str,
        escrow_bank: str,
        payment_mode: str = "UPI",
        objective: str = "balanced",
        weights: dict | None = None,
    ) -> dict:
        routes = compute_domestic_routes(
            payer_bank=payer_bank,
            escrow_bank=escrow_bank,
            mode=payment_mode,
            objective=objective,
        )
        return {
            "dijkstra": routes["dijkstra"],
            "greedy": routes["greedy"],
            "bfs": routes["bfs"],
        }


def load_network_from_db() -> DomesticNetwork:
    return DomesticNetwork()
