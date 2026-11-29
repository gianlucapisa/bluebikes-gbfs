"""Robust LP: 06:00 target inventory y_i per station (PLAN.md 4.5, D12, D13, D24).

Net outflow d_i is anywhere in [lo_i, hi_i] = [f_i - k s_i, f_i + k s_i]. Each worst case sits at a
known end of the interval, so the robust problem is an LP:

    min  sum_i (e u_i + f v_i) + lambda * 1/2 sum_i w_i
    s.t. u_i >= hi_i - y_i                 worst-case failed pickups (top of the interval)
         v_i >= y_i - C_i - lo_i           worst-case failed returns (bottom of the interval)
         w_i >= y_i - b_i, w_i >= b_i - y_i   bikes moved at station i
         sum_i y_i = sum_i b_i             vans move bikes, they don't create them
         1/2 sum_i w_i <= M                van budget (skipped when M is None)
         0 <= y_i <= C_i,  u_i, v_i, w_i >= 0

y is rounded to integers and the total is repaired so sum y = sum b exactly.
In code the forecast is `fc` and the return cost is `cost_f`, so the two "f"s don't collide.

Usage (from the repo root):
    python -m model.lp                       # every tuning + test morning, k = config.K, no budget
    python -m model.lp --date 2026-11-17 --k 2 --M 300
"""
import argparse
from datetime import date

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import linprog

from model import config
from model.evaluate import night
from model.forecast import baseline
from model.log_flows import station_list


def instance(d: date, fc: pd.DataFrame | None = None) -> pd.DataFrame:
    """b, C, obs06, f, s per station for the night before morning d (active, non-valet stations)."""
    nt = night(d)
    nt = nt[nt.index.isin(station_list().station_id)]
    fc = baseline(d) if fc is None else fc
    return nt.join(fc[["f", "s"]], how="left").fillna({"f": 0.0, "s": 0.0})


def solve(inst: pd.DataFrame, k: float = config.K, M: float | None = config.M_BIKES,
          e: float = config.E_FAILED_PICKUP, cost_f: float = config.F_FAILED_RETURN,
          lam: float = config.LAMBDA_PER_BIKE) -> pd.DataFrame:
    """Solve the robust LP for one night. inst needs columns b, C, f, s. Returns one row per station."""
    n = len(inst)
    b = inst.b.to_numpy(float)
    C = inst.C.to_numpy(float)
    hi = (inst.f + k * inst.s).to_numpy(float)
    lo = (inst.f - k * inst.s).to_numpy(float)

    # variables x = [y, u, v, w], each of length n
    c = np.concatenate([np.zeros(n), np.full(n, e), np.full(n, cost_f), np.full(n, lam / 2)])
    I = sparse.identity(n, format="csr")
    Z = sparse.csr_matrix((n, n))
    A_ub = sparse.vstack([
        sparse.hstack([-I, -I, Z, Z]),    # -y - u <= -hi
        sparse.hstack([I, Z, -I, Z]),     #  y - v <= C + lo
        sparse.hstack([I, Z, Z, -I]),     #  y - w <= b
        sparse.hstack([-I, Z, Z, -I]),    # -y - w <= -b
    ])
    b_ub = np.concatenate([-hi, C + lo, b, -b])
    if M is not None:
        budget = sparse.hstack([sparse.csr_matrix((1, 3 * n)), sparse.csr_matrix(np.full((1, n), 0.5))])
        A_ub = sparse.vstack([A_ub, budget])
        b_ub = np.append(b_ub, M)
    A_eq = sparse.hstack([sparse.csr_matrix(np.ones((1, n))), sparse.csr_matrix((1, 3 * n))])
    bounds = [(0, ci) for ci in C] + [(0, None)] * (3 * n)

    res = linprog(c, A_ub=A_ub.tocsr(), b_ub=b_ub, A_eq=A_eq.tocsr(), b_eq=[b.sum()],
                  bounds=bounds, method="highs")
    if res.status != 0:
        raise RuntimeError(f"LP failed: {res.message}")
    y = _round_keep_total(res.x[:n], b, C)

    out = inst[["b", "C", "f", "s"]].copy()
    out["lo"], out["hi"] = lo, hi
    out["y"] = y.astype(int)
    out["move"] = out.y - out.b
    out["wc_failed_pickups"] = np.maximum(0, hi - y)
    out["wc_failed_returns"] = np.maximum(0, y - C - lo)
    out.attrs.update(objective=res.fun, k=k, M=M, bikes_moved=int(np.abs(out.move).sum() // 2))
    return out


def _round_keep_total(y: np.ndarray, b: np.ndarray, C: np.ndarray) -> np.ndarray:
    """Round y to integers in [0, C], then nudge the stations with the largest rounding error until sum y = sum b."""
    r = np.clip(np.round(y), 0, C)
    gap = int(round(b.sum() - r.sum()))
    err = y - r                                    # > 0: rounded down, a candidate to go up
    order = np.argsort(-err) if gap > 0 else np.argsort(err)
    step = 1 if gap > 0 else -1
    for i in order:
        if gap == 0:
            break
        if 0 <= r[i] + step <= C[i]:
            r[i] += step
            gap -= step
    return r


def summary(sol: pd.DataFrame) -> dict:
    """Worst-case totals before (y = b) and after the LP, for a quick read."""
    lo, hi, b, C = sol.lo, sol.hi, sol.b, sol.C
    before_fp = np.maximum(0, hi - b).sum()
    before_fr = np.maximum(0, b - C - lo).sum()
    return {
        "stations": len(sol), "visited": int((sol.move != 0).sum()),
        "bikes_moved": sol.attrs["bikes_moved"],
        "wc_FP_before": round(before_fp, 1), "wc_FP_after": round(sol.wc_failed_pickups.sum(), 1),
        "wc_FR_before": round(before_fr, 1), "wc_FR_after": round(sol.wc_failed_returns.sum(), 1),
        "objective": round(sol.attrs["objective"], 1),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="morning YYYY-MM-DD (default: every tuning + test morning logged)")
    ap.add_argument("--k", type=float, default=config.K)
    ap.add_argument("--M", type=float, default=config.M_BIKES, help="van budget in bikes (default: none)")
    a = ap.parse_args()
    nights = pd.read_parquet(config.OUT / "night_inventory.parquet", columns=["date"])
    logged = set(pd.to_datetime(nights.date).dt.date)
    days = [date.fromisoformat(a.date)] if a.date else \
        [d for d in sorted(config.TUNING_DAYS + config.TEST_DAYS) if d in logged]
    fc = baseline(days[0])
    w = fc.attrs["window"]
    print(f"forecast: 8-week baseline, {w[0]} -> {w[1]} ({w[2]} model days); k = {a.k}, M = {a.M}")
    rows = []
    for d in days:
        sol = solve(instance(d, fc), k=a.k, M=a.M)
        rows.append({"date": d, **summary(sol)})
    print(pd.DataFrame(rows).to_string(index=False))
