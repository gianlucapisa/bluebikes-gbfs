"""Scenario (stochastic) LP for the 06:00 targets, with VSS and EVPI (PLAN.md Phase 3b, D25).

Scenarios = past weekday mornings from the trips (model/scenarios.py), 5-minute steps, so unlike the
robust LP (which only sees the net 06-10 total) this model sees the ORDER of events: a station can run
empty at 08:00 and fill up at 09:30 in the same morning.

For one night (b_i bikes at 02:00, C_i usable docks), with G_i(x) = average over scenarios of
e * FP_is(x) + f * FR_is(x) for a 06:00 start x (convex, piecewise linear on integers):

    min  sum_i G_i(y_i) + lambda * 1/2 sum_i |y_i - b_i|
    s.t. sum_i y_i = sum_i b_i,   0 <= y_i <= C_i

Written as an LP with one variable per unit step: y_i = sum_k z_ik, z_ik in [0, 1], cost
G_i(0) + sum_k (G_i(k) - G_i(k-1)) z_ik. The steps get dearer as k grows (convexity), so the LP fills
them in order and y comes out integral. About 11,000 variables, HiGHS, well under a second.

Comparisons on the same scenarios (classic stochastic programming):
    RP  = recourse problem: the optimum above (expected cost of the stochastic solution)
    EV  = mean-value problem: replace the scenarios by their average morning, solve; EEV = its
          expected cost over the real scenarios.          VSS  = EEV - RP  (value of the stochastic solution)
    WS  = wait-and-see: solve each scenario knowing it, average the costs.   EVPI = RP - WS
Out of sample, the targets are routed and replayed on the logged mornings like every other policy
(run_experiments.py, policy "slp").

Usage (from the repo root):
    python -m model.stochastic                 # VSS / EVPI per tuning + test night
    python -m model.stochastic --window all
"""
import argparse
from datetime import date, timedelta

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import linprog

from model import config
from model import scenarios as sc

WINDOWS = {"8w": 8, "16w": 16, "all": None}       # weeks of scenarios before the trips end (Oct 31)


def scenario_set(window: str = "8w") -> dict:
    """Scenarios in the window: the last N weeks of trips (all November mornings use the same set)."""
    z = sc.load()
    if WINDOWS[window] is None:
        return z
    end = max(z["dates"])
    return sc.load(start=end - timedelta(weeks=WINDOWS[window]) + timedelta(days=1), end=end)


def curves(inst: pd.DataFrame, scen: dict, e=config.E_FAILED_PICKUP, cost_f=config.F_FAILED_RETURN,
           mean_path: bool = False, center: bool = config.SLP_CENTER) -> np.ndarray:
    """Per-scenario cost e*FP + f*FR for every start x = 0..max C, rows = inst.index. Shape (S, N, X+1).
    mean_path=True: one scenario, the average morning (the EV problem).
    center=True: shift each station's scenarios (evenly over the 48 steps) so their mean net outflow equals
    the forecast inst.f; the scenarios keep their shape and spread but use the same forecast as the robust LP."""
    pos = scen["ids"].get_indexer(inst.index)
    step = (scen["R"] - scen["P"])
    step = np.where(pos[None, :, None] >= 0, step[:, np.maximum(pos, 0), :], 0.0).astype(np.float32)
    if center:
        net = -step.sum(axis=2).mean(axis=0)                      # mean net outflow per station
        shift = (net - inst.f.to_numpy(np.float32)) / step.shape[2]
        step = step + shift[None, :, None].astype(np.float32)
    if mean_path:
        step = step.mean(axis=0, keepdims=True)
    fp, fr = sc.cost_curves(step, inst.C.to_numpy())
    return e * fp + cost_f * fr


def solve_curve(G: np.ndarray, b: np.ndarray, C: np.ndarray, lam=config.LAMBDA_PER_BIKE,
                M: float | None = None, info: dict | None = None) -> tuple[np.ndarray, float]:
    """min sum_i G[i, y_i] + lam/2 sum |y - b|, sum y = sum b, 0 <= y <= C (and 1/2 sum |y - b| <= M if given).
    G: (N, X+1), inf above C. Returns integer y and the optimal objective."""
    N = len(b)
    C = C.astype(int)
    rows, steps = [], []
    for i in range(N):
        d = np.diff(G[i, :C[i] + 1])
        rows.append(np.full(len(d), i))
        steps.append(d)
    rows = np.concatenate(rows)
    dG = np.concatenate(steps).astype(float)
    K = len(dG)
    # x = [z (K), w (N)]
    Zy = sparse.csr_matrix((np.ones(K), (rows, np.arange(K))), shape=(N, K))   # y_i = sum_k z_ik
    I = sparse.identity(N, format="csr")
    A_ub = sparse.vstack([sparse.hstack([Zy, -I]), sparse.hstack([-Zy, -I])])  # +-(y - b) <= w
    b_ub = np.concatenate([b, -b]).astype(float)
    if M is not None:                                                       # bike budget
        A_ub = sparse.vstack([A_ub, sparse.hstack([sparse.csr_matrix((1, K)), sparse.csr_matrix(np.full((1, N), 0.5))])])
        b_ub = np.append(b_ub, M)
    A_eq = sparse.hstack([sparse.csr_matrix(np.ones((1, K))), sparse.csr_matrix((1, N))])
    c = np.concatenate([dG, np.full(N, lam / 2)])
    bounds = [(0, 1)] * K + [(0, None)] * N
    res = linprog(c, A_ub=A_ub.tocsr(), b_ub=b_ub, A_eq=A_eq.tocsr(), b_eq=[b.sum()], bounds=bounds, method="highs")
    if res.status != 0:
        raise RuntimeError(f"stochastic LP failed: {res.message}")
    y_frac = Zy @ res.x[:K]
    if info is not None:                                                    # integrality check (netflow.py)
        info["fractional"] = int((np.abs(y_frac - np.round(y_frac)) > 1e-6).sum())
    from model.lp import _round_keep_total
    y = _round_keep_total(y_frac, b.astype(float), C.astype(float)).astype(int)
    obj = G[np.arange(N), y].sum() + lam / 2 * np.abs(y - b).sum()
    return y, float(obj)


def expected_cost(Gs: np.ndarray, y: np.ndarray, b: np.ndarray, lam=config.LAMBDA_PER_BIKE) -> float:
    """Average over scenarios of the failure cost at start y, plus the moving cost."""
    N = len(y)
    return float(Gs[:, np.arange(N), y].sum(axis=1).mean() + lam / 2 * np.abs(y - b).sum())


def solve(inst: pd.DataFrame, scen: dict, lam=config.LAMBDA_PER_BIKE, e=config.E_FAILED_PICKUP,
          cost_f=config.F_FAILED_RETURN, mean_path: bool = False, Gs: np.ndarray | None = None) -> pd.DataFrame:
    """Targets y per station in the format routing.route expects; attrs carry G (expected curve) and the objective."""
    Gs = curves(inst, scen, e, cost_f, mean_path) if Gs is None else Gs
    G = Gs.mean(axis=0)
    b, C = inst.b.to_numpy(int), inst.C.to_numpy(int)
    y, obj = solve_curve(G, b, C, lam)
    out = inst[["b", "C"]].copy()
    out["f"], out["s"] = inst.get("f", 0.0), inst.get("s", 0.0)
    out["lo"], out["hi"] = out.f, out.f                  # unused when routing gets score_fn
    out["y"] = y
    out["move"] = out.y - out.b
    out.attrs.update(objective=obj, G=G, lam=lam, bikes_moved=int(np.abs(out.move).sum() // 2))
    return out


def score_fn(sol: pd.DataFrame):
    """Routing plan score for the stochastic targets: expected failure cost avoided minus moving cost."""
    G, b, lam = sol.attrs["G"], sol.b.to_numpy(int), sol.attrs["lam"]
    rows = np.arange(len(b))
    base = G[rows, b].sum()
    return lambda reached, moved: base - G[rows, reached.astype(int)].sum() - lam * moved


def vss_evpi(inst: pd.DataFrame, scen: dict, lam=config.LAMBDA_PER_BIKE) -> dict:
    Gs = curves(inst, scen)
    b, C = inst.b.to_numpy(int), inst.C.to_numpy(int)
    rp = solve(inst, scen, lam=lam, Gs=Gs)
    ev = solve(inst, scen, lam=lam, mean_path=True)
    eev = expected_cost(Gs, ev.y.to_numpy(), b, lam)
    ws = np.mean([solve_curve(Gs[s], b, C, lam)[1] for s in range(len(Gs))])
    stay = expected_cost(Gs, b, b, lam)
    return {"scenarios": len(Gs), "no_moves": stay, "EEV": eev, "RP": rp.attrs["objective"], "WS": ws,
            "VSS": eev - rp.attrs["objective"], "EVPI": rp.attrs["objective"] - ws,
            "moved_RP": rp.attrs["bikes_moved"], "moved_EV": ev.attrs["bikes_moved"]}


if __name__ == "__main__":
    from model import lp
    from model.forecast import ols
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", choices=list(WINDOWS), default="8w")
    a = ap.parse_args()
    scen = scenario_set(a.window)
    nights = pd.read_parquet(config.OUT / "night_inventory.parquet", columns=["date"])
    logged = set(pd.to_datetime(nights.date).dt.date)
    days = [d for d in sorted(config.TUNING_DAYS + config.TEST_DAYS) if d in logged]
    rows = []
    for d in days:
        r = vss_evpi(lp.instance(d, ols(d)), scen)
        rows.append({"date": d, "role": "tuning" if d in config.TUNING_DAYS else "test", **r})
        print({k: (round(v, 1) if isinstance(v, float) else v) for k, v in rows[-1].items()}, flush=True)
    t = pd.DataFrame(rows).round(1)
    config.RESULTS.mkdir(exist_ok=True)
    t.to_csv(config.RESULTS / f"vss_evpi_{a.window}.csv", index=False)
    m = t[["no_moves", "EEV", "RP", "WS", "VSS", "EVPI"]].mean()
    print(f"\nwindow {a.window}, {t.scenarios.iloc[0]} scenarios; mean per night (expected cost, $):")
    print(m.round(1).to_string())
    print(f"VSS = {m.VSS / m.EEV:.1%} of EEV;  EVPI = {m.EVPI / m.RP:.1%} of RP")
