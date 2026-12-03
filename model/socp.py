"""Robust night targets with an ellipsoidal (2-norm) uncertainty set: a SOCP (PLAN.md Phase 3b, D25).

Net outflow 06-10 at station i: d_i = f_i + s_i z_i (f = forecast, s = October error sd, z = error in sds).
Uncertainty set: the ball ||z||_2 <= Gamma, cut by a box |z_i| <= K so no single station can be off by
Gamma sds (Gamma = tau sqrt(n); K = 3 as in the two-stage model):

    U = { z : ||z||_2 <= Gamma,  ||z||_inf <= K }

The 2-norm spreads the error over all stations in proportion to how much it hurts (the worst z is
parallel to the damage vector), unlike the box (every station at its worst) or the 1-norm (one station).

Failure cost at station i, as a function of z_i, is convex and piecewise linear. Upper bound it by the chord
between z = 0 and |z| = K (exact at both ends):
    cost_i(z_i) <= a_i + delta_i |z_i|,   a_i = cost at z = 0,  g_i = cost at |z| = K (worse sign),
    delta_i = (g_i - a_i) / K
Worst case:  sum_i a_i + max_{z in U} sum_i delta_i |z_i|.  The inner max is a support function; its dual
(the dual norm of the intersection = infimal convolution of the dual norms, 2-norm and 1-norm) is

    max_{z in U} delta' |z|  =  min_{p, q >= 0, p + q >= delta}  Gamma ||p||_2 + K sum_i q_i

so the robust problem is one SOCP:

    min   sum_i a_i + Gamma ||p||_2 + K sum_i q_i + lambda/2 sum_i w_i
    s.t.  a_i >= e (f_i - y_i),            a_i >= cost_f (y_i - C_i - f_i),            a_i >= 0
          g_i >= e (f_i + K s_i - y_i),    g_i >= cost_f (y_i - C_i - f_i + K s_i),    g_i >= 0
          p_i + q_i >= (g_i - a_i) / K,    p, q >= 0
          w_i >= |y_i - b_i|,   sum_i y_i = sum_i b_i,   0 <= y_i <= C_i      (+ 1/2 sum w <= M)

Gamma = 0 gives back the deterministic LP (k = 0). Solved with cvxpy (Clarabel, interior point).

Usage (from the repo root):
    python -m model.socp --tau 0.25 0.5 1 2        # all tuning + test days, 06-10 and 06-24
"""
import argparse
import time

import cvxpy as cp
import numpy as np
import pandas as pd

from model import config, evaluate, lp, routing, stochastic
from model.day_experiments import replay_timed
from model.forecast import ols
from model.log_flows import load as load_flows

KBAR = 3.0


def solve(inst: pd.DataFrame, tau: float, K: float = KBAR, M: float | None = config.M_BIKES,
          e=config.E_FAILED_PICKUP, cost_f=config.F_FAILED_RETURN, lam=config.LAMBDA_PER_BIKE) -> pd.DataFrame:
    n = len(inst)
    b, C = inst.b.to_numpy(float), inst.C.to_numpy(float)
    f, s = inst.f.to_numpy(float), inst.s.to_numpy(float)
    gamma = tau * np.sqrt(n)
    y, a, g, p, q, w = (cp.Variable(n) for _ in range(6))
    cons = [a >= e * (f - y), a >= cost_f * (y - C - f), a >= 0,
            g >= e * (f + K * s - y), g >= cost_f * (y - C - f + K * s), g >= 0,
            p + q >= (g - a) / K, p >= 0, q >= 0,
            w >= y - b, w >= b - y, cp.sum(y) == b.sum(), y >= 0, y <= C]
    if M is not None:
        cons.append(cp.sum(w) / 2 <= M)
    obj = cp.sum(a) + gamma * cp.norm(p, 2) + K * cp.sum(q) + lam / 2 * cp.sum(w)
    t0 = time.time()
    prob = cp.Problem(cp.Minimize(obj), cons)
    prob.solve(solver=cp.CLARABEL)
    if prob.status not in ("optimal", "optimal_inaccurate"):
        raise RuntimeError(f"SOCP failed: {prob.status}")
    yv = lp._round_keep_total(y.value, b, C).astype(int)
    out = inst[["b", "C", "f", "s"]].copy()
    out["lo"], out["hi"] = out.f, out.f                       # unused: routing gets score_fn
    out["y"] = yv
    out["move"] = out.y - out.b
    out.attrs.update(objective=prob.value, tau=tau, gamma=gamma, secs=time.time() - t0, y_cont=y.value,
                     bikes_moved=int(np.abs(out.move).sum() // 2))
    return out


def worst_extra(delta: np.ndarray, gamma: float, K: float = KBAR) -> float:
    """max sum delta_i t_i over ||t||_2 <= gamma, 0 <= t <= K (t = |z|): t_i = min(K, c delta_i), c by bisection."""
    d = np.maximum(delta, 0)
    if gamma <= 0 or not d.any():
        return 0.0
    if K * np.sqrt((d > 0).sum()) <= gamma:
        return K * d.sum()
    lo_c, hi_c = 0.0, K / d[d > 0].min()
    for _ in range(60):
        c = (lo_c + hi_c) / 2
        if np.linalg.norm(np.minimum(K, c * d)) > gamma:
            hi_c = c
        else:
            lo_c = c
    return float(d @ np.minimum(K, lo_c * d))


def robust_cost(x, inst, gamma, K=KBAR, e=config.E_FAILED_PICKUP, cost_f=config.F_FAILED_RETURN) -> float:
    """The SOCP's worst-case failure cost of a start inventory x (for scoring routes)."""
    C, f, s = inst.C.to_numpy(float), inst.f.to_numpy(float), inst.s.to_numpy(float)
    cost = lambda d: e * np.maximum(0, d - x) + cost_f * np.maximum(0, x - C - d)
    a = cost(f)
    g = np.maximum(cost(f + K * s), cost(f - K * s))
    return float(a.sum() + worst_extra((g - a) / K, gamma, K))


def score_fn(sol: pd.DataFrame, inst: pd.DataFrame):
    gamma, b = sol.attrs["gamma"], sol.b.to_numpy(float)
    i = inst.reindex(sol.index)
    base = robust_cost(b, i, gamma)
    return lambda reached, moved: base - robust_cost(reached.astype(float), i, gamma) - config.LAMBDA_PER_BIKE * moved


def main(taus: list[float], tries: int):
    morning, day = load_flows(), load_flows(day=True)
    nights = pd.read_parquet(config.OUT / "night_inventory.parquet", columns=["date"])
    logged = set(pd.to_datetime(nights.date).dt.date) & set(day.date)
    days = [d for d in sorted(config.TUNING_DAYS + config.TEST_DAYS) if d in logged]
    scen = stochastic.scenario_set(config.SLP_WINDOW)
    rows, net = [], None
    for d in days:
        t0 = time.time()
        inst = lp.instance(d, ols(d))
        net = net if net is not None else routing.network(inst.index)
        plans = [("lp_k0", lp.solve(inst, k=0, M=None), None), ("lp_k1", lp.solve(inst, k=1, M=None), None)]
        sl = stochastic.solve(inst, scen)
        plans.append(("slp", sl, stochastic.score_fn(sl)))
        for tau in taus:
            so = solve(inst, tau, M=None)
            plans.append((f"socp_t{tau:g}", so, score_fn(so, inst)))
        fm, fd = morning[morning.date == d], day[day.date == d]
        for name, sol, sfn in plans:
            res = routing.route(sol, net, tries=tries, score_fn=sfn)
            routing.check(res, sol)
            start = evaluate.start_inventory(inst, res["reached"])
            m = evaluate.replay(start, inst.C, fm)
            full, _ = replay_timed(start, inst.C, fd, None)
            moved = res["stats"]["bikes_moved"]
            rows.append({"date": d, "role": "tuning" if d in config.TUNING_DAYS else "test", "policy": name,
                         "moved": moved, "asked": sol.attrs.get("bikes_moved"),
                         "solve_secs": round(sol.attrs.get("secs", np.nan), 2),
                         "FP_0610": m.failed_pickups.sum(), "FR_0610": m.failed_returns.sum(),
                         "FP_day": full.failed_pickups.sum(), "FR_day": full.failed_returns.sum()})
        print(f"{d}  {time.time() - t0:.0f}s", flush=True)
    t = pd.DataFrame(rows)
    e, f = config.E_FAILED_PICKUP, config.F_FAILED_RETURN
    t["obj_0610"] = e * t.FP_0610 + f * t.FR_0610 + config.LAMBDA_PER_BIKE * t.moved
    t["obj_day"] = e * t.FP_day + f * t.FR_day + config.LAMBDA_PER_BIKE * t.moved
    config.RESULTS.mkdir(exist_ok=True)
    t.to_csv(config.RESULTS / "socp_runs.csv", index=False)
    g = t.groupby(["role", "policy"], sort=False)[["FP_0610", "FR_0610", "moved", "obj_0610", "FP_day", "FR_day",
                                                    "obj_day", "solve_secs"]].agg(
        {"FP_0610": "sum", "FR_0610": "sum", "moved": "sum", "obj_0610": "sum", "FP_day": "sum", "FR_day": "sum",
         "obj_day": "sum", "solve_secs": "mean"}).reset_index()
    g.to_csv(config.RESULTS / "socp_table.csv", index=False)
    print(g.round(1).to_string(index=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tau", type=float, nargs="+", default=[0.25, 0.5, 1, 2])
    ap.add_argument("--tries", type=int, default=config.ROUTING_TRIES)
    a = ap.parse_args()
    main(a.tau, a.tries)
