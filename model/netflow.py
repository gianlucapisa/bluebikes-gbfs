"""Min-cost network flow version of the night target problem (PLAN.md Phase 3b, D25).

The stochastic target LP (model/stochastic.py)

    min  sum_i G_i(y_i) + lambda/2 sum_i |y_i - b_i|
    s.t. sum_i y_i = sum_i b_i,  0 <= y_i <= C_i      (optionally 1/2 sum |y - b| <= M)

with G_i convex and piecewise linear on the integers is a min-cost flow on this network:

    S --[cap b_i, 0]--> i                      every bike starts at its station
    i --[inf, lambda/2]--> H_in                a van picks a bike up at i
    H_in --[cap M, 0]--> H_out                 the bike budget (inf without one)
    H_out --[inf, lambda/2]--> j               a van drops it at j
    i --[unit arcs k = 1..C_i, cost G_i(k) - G_i(k-1)]--> T     the bike is at i at 06:00

Flow into T from i is y_i. By convexity the k-th unit arc is never cheaper than the (k-1)-th, so the
cheapest flow fills them in order and sum of arc costs = G_i(y_i) - G_i(0). Supplies and capacities are
integers, so the optimal flow is integral: no rounding, unlike the LP (total unimodularity).

Three solvers on the same network:
    ssp       our successive shortest paths: Dijkstra with node potentials (reduced costs >= 0), one
              unit per augmentation. The parallel unit arcs i->T are kept implicitly: only the next free
              one (forward) and the last used one (backward) can be on a shortest path.
    networkx  network simplex (networkx.network_simplex), costs scaled to integers (x 10^4)
    highs     the LP in model/stochastic.solve_curve (HiGHS), for reference

Usage (from the repo root):
    python -m model.netflow                       # all tuning + test nights, no budget and M = 240
"""
import argparse
import heapq
import time

import numpy as np
import pandas as pd

from model import config, stochastic

INF = float("inf")


def _steps(G: np.ndarray, C: np.ndarray) -> list[np.ndarray]:
    return [np.diff(G[i, :C[i] + 1]).astype(float) for i in range(len(C))]


def ssp(G: np.ndarray, b: np.ndarray, C: np.ndarray, lam=config.LAMBDA_PER_BIKE, M: float | None = None) -> dict:
    """Successive shortest paths. Nodes: 0 = S, 1..N stations, N+1 = H_in, N+2 = H_out, N+3 = T."""
    t0 = time.time()
    N = len(b)
    b, C = b.astype(int), C.astype(int)
    dG = _steps(G, C)
    S, HI, HO, T = 0, N + 1, N + 2, N + 3
    half = lam / 2
    cap_h = INF if M is None else float(M)
    # flows
    src = np.zeros(N, int)        # S -> i
    out = np.zeros(N, int)        # i -> H_in
    inn = np.zeros(N, int)        # H_out -> i
    y = np.zeros(N, int)          # i -> T (number of unit arcs used)
    hub = 0                       # H_in -> H_out

    def arcs(u):
        """Residual arcs out of u: (v, cost, kind, station)."""
        if u == S:
            for i in range(N):
                if src[i] < b[i]:
                    yield i + 1, 0.0, "src", i
        elif u <= N:
            i = u - 1
            if src[i] > 0:
                yield S, 0.0, "src-", i
            yield HI, half, "out", i
            if inn[i] > 0:
                yield HO, -half, "inn-", i
            if y[i] < C[i]:
                yield T, dG[i][y[i]], "y", i
        elif u == HI:
            for i in range(N):
                if out[i] > 0:
                    yield i + 1, -half, "out-", i
            if hub < cap_h:
                yield HO, 0.0, "hub", -1
        elif u == HO:
            for i in range(N):
                yield i + 1, half, "inn", i
            if hub > 0:
                yield HI, 0.0, "hub-", -1
        else:                      # T
            for i in range(N):
                if y[i] > 0:
                    yield i + 1, -dG[i][y[i] - 1], "y-", i

    # initial potentials = shortest distances from S with zero flow (the graph is acyclic then)
    pi = np.zeros(N + 4)
    pi[HI] = 0.0 + half
    pi[HO] = pi[HI]
    pi[1:N + 1] = 0.0                                    # min(0, via the hub: lambda) = 0
    pi[T] = min(d[0] for d in dG if len(d))
    total, augments, iters_secs = int(b.sum()), 0, []
    while augments < total:
        dist = np.full(N + 4, INF)
        dist[S] = 0.0
        pred = [None] * (N + 4)
        done = np.zeros(N + 4, bool)
        heap = [(0.0, S)]
        while heap:
            d, u = heapq.heappop(heap)
            if done[u]:
                continue
            done[u] = True
            if u == T:
                break
            for v, c, kind, i in arcs(u):
                nd = d + c + pi[u] - pi[v]                # reduced cost >= 0
                if nd < dist[v] - 1e-12:
                    dist[v] = nd
                    pred[v] = (u, kind, i)
                    heapq.heappush(heap, (nd, v))
        if not done[T]:
            raise RuntimeError("no augmenting path: infeasible")
        pi = pi + np.minimum(dist, dist[T])
        v = T
        while v != S:                                     # push one unit along the path
            u, kind, i = pred[v]
            if kind == "src": src[i] += 1
            elif kind == "src-": src[i] -= 1
            elif kind == "out": out[i] += 1
            elif kind == "out-": out[i] -= 1
            elif kind == "inn": inn[i] += 1
            elif kind == "inn-": inn[i] -= 1
            elif kind == "y": y[i] += 1
            elif kind == "y-": y[i] -= 1
            elif kind == "hub": hub += 1
            elif kind == "hub-": hub -= 1
            v = u
        augments += 1
    obj = float(G[np.arange(N), y].sum() + half * np.abs(y - b).sum())
    return {"y": y, "objective": obj, "secs": time.time() - t0, "augmentations": augments,
            "moved": int(np.abs(y - b).sum() // 2)}


def network_simplex(G: np.ndarray, b: np.ndarray, C: np.ndarray, lam=config.LAMBDA_PER_BIKE,
                    M: float | None = None, scale: float = 1e4) -> dict:
    """Same network in networkx (unit arcs i->T as explicit parallel arcs via a middle node each)."""
    import networkx as nx
    t0 = time.time()
    N = len(b)
    b, C = b.astype(int), C.astype(int)
    dG = _steps(G, C)
    g = nx.DiGraph()
    g.add_node("T", demand=int(b.sum()))
    w = lambda x: int(round(x * scale))
    for i in range(N):
        g.add_node(i, demand=-int(b[i]))
        g.add_edge(i, "Hin", weight=w(lam / 2))
        g.add_edge("Hout", i, weight=w(lam / 2))
        for k, c in enumerate(dG[i]):                      # DiGraph: one middle node per unit arc
            g.add_edge(i, (i, k), capacity=1, weight=w(c))
            g.add_edge((i, k), "T", capacity=1, weight=0)
    g.add_edge("Hin", "Hout", **({} if M is None else {"capacity": int(M)}), weight=0)
    build = time.time() - t0
    _, flow = nx.network_simplex(g)
    y = np.array([sum(flow[i][(i, k)] for k in range(len(dG[i]))) for i in range(N)])
    obj = float(G[np.arange(N), y].sum() + lam / 2 * np.abs(y - b).sum())
    return {"y": y, "objective": obj, "secs": time.time() - t0, "build_secs": build,
            "nodes": g.number_of_nodes(), "arcs": g.number_of_edges(), "moved": int(np.abs(y - b).sum() // 2)}


def highs(G: np.ndarray, b: np.ndarray, C: np.ndarray, lam=config.LAMBDA_PER_BIKE, M: float | None = None) -> dict:
    t0 = time.time()
    info = {}
    y, obj = stochastic.solve_curve(G, b.astype(int), C.astype(int), lam, M=M, info=info)
    return {"y": y, "objective": obj, "secs": time.time() - t0, "moved": int(np.abs(y - b).sum() // 2), **info}


def run_night(d, scen, M_values=(None, 240)) -> list[dict]:
    from model import lp
    from model.forecast import ols
    inst = lp.instance(d, ols(d))
    G = stochastic.curves(inst, scen).mean(axis=0)
    b, C = inst.b.to_numpy(int), inst.C.to_numpy(int)
    rows = []
    for M in M_values:
        res = {"ssp": ssp(G, b, C, M=M), "networkx": network_simplex(G, b, C, M=M), "highs": highs(G, b, C, M=M)}
        for name, r in res.items():
            rows.append({"date": d, "role": "tuning" if d in config.TUNING_DAYS else "test",
                         "budget": "none" if M is None else int(M), "solver": name, "stations": len(b),
                         "bikes": int(b.sum()), "objective": round(r["objective"], 3), "moved": r["moved"],
                         "secs": round(r["secs"], 3), "same_y_as_ssp": bool(np.array_equal(r["y"], res["ssp"]["y"])),
                         "augmentations": r.get("augmentations"), "arcs": r.get("arcs"),
                         "lp_fractional_stations": r.get("fractional")})
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=None, help="only the first N nights")
    a = ap.parse_args()
    scen = stochastic.scenario_set(config.SLP_WINDOW)
    nights = pd.read_parquet(config.OUT / "night_inventory.parquet", columns=["date"])
    logged = set(pd.to_datetime(nights.date).dt.date)
    days = [d for d in sorted(config.TUNING_DAYS + config.TEST_DAYS) if d in logged][:a.days]
    rows = []
    for d in days:
        rows += run_night(d, scen)
        print(pd.DataFrame(rows[-6:])[["date", "budget", "solver", "objective", "moved", "secs", "same_y_as_ssp"]]
              .to_string(index=False, header=len(rows) == 6), flush=True)
    t = pd.DataFrame(rows)
    config.RESULTS.mkdir(exist_ok=True)
    t.to_csv(config.RESULTS / "netflow.csv", index=False)
    print(t.groupby(["budget", "solver"], sort=False).agg(
        objective=("objective", "sum"), moved=("moved", "sum"), secs_mean=("secs", "mean"),
        same_y=("same_y_as_ssp", "mean")).round(3).to_string())
