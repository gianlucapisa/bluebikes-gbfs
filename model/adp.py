"""Multi-step rebalancing by approximate dynamic programming (PLAN.md Phase 3b, D25).

The day 06-24 is cut into decision epochs. The night shift (00-06) sets the 06:00 bikes; during the day the
same 4 vans work short shifts that start at each epoch. Total van time is the same as the 2-step model:
night 6 h + day 6 h, the day hours split evenly over the day epochs (and the bike budget with them).

Exact DP is impossible (the state is the inventory of 578 stations). We use separable value functions,
V_t(x) ~ sum_i V_{t,i}(x_i), computed station by station by backward recursion over the scenarios
(the last 8 weeks of weekdays, probability 1/S each, 06-10 centred on the forecast as everywhere else):

    W_{K,i}(x)   = 0                                                              (24:00)
    V_{k,i}(z)   = (1/S) sum_s [ cost_{k,i,s}(z) + W_{k+1,i}(end_{k,i,s}(z)) ]    z = bikes right after epoch k
    W_{k,i}(x)   = min_z  (lambda + mu)/2 |z - x| + V_{k,i}(z)                    x = bikes found at epoch k

cost_{k,i,s}(z) = e FP + f FR over the 5-minute replay of segment k from z; end = inventory at the next
epoch (linear interpolation of W between integers). The coupling between stations (vans are shared,
bikes added = bikes removed, a budget per epoch) is relaxed with a price mu per bike moved (Lagrangian
relaxation of the van budget), chosen on the tuning days.

Forward, in the replay of the real day: at each epoch we see the real inventory x, solve
    min sum_i V_{k,i}(y_i) + lambda/2 sum |y - x|,  sum y = sum x,  1/2 sum |y - x| <= M_k
(the min-cost flow / LP of stochastic.solve_curve with G = V_k), route it with the epoch's shift, and
replay to the next epoch (stops take effect when the van leaves the station).

Policies: dp1 = night only, dp2 = night + 12:00 (6 h), dp3 = night + 11 and 15 (3 h each),
dp4 = night + 10, 13, 16 (2 h each).

Usage (from the repo root):
    python -m model.adp --tuning-only --mu 0 1 3      # choose mu
    python -m model.adp --mu 1                        # all days
"""
import argparse
import time

import numpy as np
import pandas as pd

from model import config, evaluate, lp, routing, stochastic, twostage
from model.day_experiments import replay_timed
from model.forecast import ols
from model.log_flows import load as load_flows

DAY_HOURS = config.MIDDAY_SHIFT_MIN // 60          # 6 h of day van time, as in the 2-step model
BUDGET = 240                                        # bikes per 6 h shift (M1 = M2 = 240)
SCHEDULES = {"dp1": [], "dp2": [12], "dp3": [11, 15], "dp4": [10, 13, 16]}
PER_H = 60 // config.STEP_MIN
H0 = config.DAY[0]
H_FC = config.MORNING[1] - config.MORNING[0]


def step_of(h: float) -> int:
    return int(round((h - H0) * PER_H))


def day_steps(inst: pd.DataFrame) -> np.ndarray:
    """5-minute net flows R - P (S, N, 216) for 06-24, rows = inst.index, 06-10 centred on the forecast."""
    z = twostage.load_day()
    pos = z["ids"].get_indexer(inst.index)
    st = (z["R"] - z["P"])
    st = np.where(pos[None, :, None] >= 0, st[:, np.maximum(pos, 0), :], 0.0).astype(np.float32)
    m = H_FC * PER_H
    net = -st[:, :, :m].sum(axis=2).mean(axis=0)
    st[:, :, :m] += ((net - inst.f.to_numpy(np.float32)) / m)[None, :, None]
    return st


def segment(st: np.ndarray, C: np.ndarray, X: int) -> tuple[np.ndarray, np.ndarray]:
    """Replay every start x = 0..X through st (S, N, T). Returns cost (S, N, X+1) and end inventory."""
    S, N, T = st.shape
    c = C.astype(np.float32)[None, :, None]
    x = np.broadcast_to(np.arange(X + 1, dtype=np.float32), (S, N, X + 1)).copy()
    x = np.minimum(x, c)
    cost = np.zeros_like(x)
    for t in range(T):
        x += st[:, :, t:t + 1]
        cost += config.E_FAILED_PICKUP * np.maximum(-x, 0) + config.F_FAILED_RETURN * np.maximum(x - c, 0)
        np.clip(x, 0, c, out=x)
    return cost, x


def interp(W: np.ndarray, x: np.ndarray, C: np.ndarray) -> np.ndarray:
    """W (N, X+1) evaluated at fractional x (S, N, X+1) in [0, C], linear between integers."""
    lo = np.floor(x).astype(int)
    hi = np.minimum(lo + 1, C[None, :, None])
    a = x - lo
    rows = np.arange(W.shape[0])[None, :, None]
    return (1 - a) * W[rows, lo] + a * W[rows, hi]


def adjust(V: np.ndarray, C: np.ndarray, unit: float) -> np.ndarray:
    """W(x) = min_z unit |z - x| + V(z) over 0 <= z <= C (distance transform), inf above C."""
    X = V.shape[1] - 1
    xs = np.arange(X + 1)
    Vm = np.where(xs[None, :] <= C[:, None], V, np.inf)
    W = (Vm[:, None, :] + unit * np.abs(xs[:, None] - xs[None, :])[None]).min(axis=2)
    return np.where(xs[None, :] <= C[:, None], W, np.inf)


def value_functions(st: np.ndarray, C: np.ndarray, epochs: list[int], mu: float) -> list[np.ndarray]:
    """V_k (N, X+1) for k = 0 (06:00, after the night) and each day epoch, by backward recursion."""
    X = int(C.max())
    bounds = [step_of(H0)] + [step_of(h) for h in epochs] + [st.shape[2]]
    W = np.zeros((len(C), X + 1), np.float32)
    Vs = []
    for k in range(len(bounds) - 2, -1, -1):
        cost, end = segment(st[:, :, bounds[k]:bounds[k + 1]], C, X)
        V = (cost + interp(W, end, C)).mean(axis=0)
        V = np.where(np.arange(X + 1)[None, :] <= C[:, None], V, np.inf)
        Vs.append(V)
        W = adjust(V, C, (config.LAMBDA_PER_BIKE + mu) / 2)
    return Vs[::-1]


def plan(V: np.ndarray, x: np.ndarray, inst: pd.DataFrame, M: float) -> pd.DataFrame:
    b = np.clip(np.round(x), 0, inst.C.to_numpy()).astype(int)
    C = inst.C.to_numpy(int)
    y, obj = stochastic.solve_curve(V, b, C, config.LAMBDA_PER_BIKE, M=M)
    sol = pd.DataFrame({"b": b, "C": C, "y": y, "f": 0.0, "s": 0.0, "lo": 0.0, "hi": 0.0}, index=inst.index)
    sol["move"] = sol.y - sol.b
    sol.attrs.update(G=V, lam=config.LAMBDA_PER_BIKE, objective=obj)
    return sol


def run_day(d, flows, policies, mus, tries, net) -> list[dict]:
    inst = lp.instance(d, ols(d))
    C = inst.C.to_numpy(int)
    st = day_steps(inst)
    fd = flows[flows.date == d]
    rows = []
    for pol in policies:
        epochs = SCHEDULES[pol]
        shift = DAY_HOURS * 60 // max(len(epochs), 1)
        M_day = BUDGET * DAY_HOURS / 6 / max(len(epochs), 1)
        for mu in (mus if epochs else [0.0]):
            t0 = time.time()
            Vs = value_functions(st, C, epochs, mu)
            night = plan(Vs[0], inst.b.to_numpy(float), inst, twostage.M1)
            res = routing.route(night, net, tries=tries, score_fn=stochastic.score_fn(night))
            x = evaluate.start_inventory(inst, res["reached"])
            out = {"date": d, "role": "tuning" if d in config.TUNING_DAYS else "test", "policy": pol, "mu": mu,
                   "epochs": len(epochs) + 1, "night_moved": res["stats"]["bikes_moved"], "day_moved": 0,
                   "FP": 0.0, "FR": 0.0, "pick_short": 0}
            bounds = [step_of(H0)] + [step_of(h) for h in epochs] + [step_of(config.DAY[1])]
            for k in range(len(bounds) - 1):
                stops = None
                if k > 0:
                    sol = plan(Vs[k], x.to_numpy(float), inst, M_day)
                    r = routing.route(sol, net, tries=tries, score_fn=stochastic.score_fn(sol), shift=shift)
                    routing.check(r, sol, shift=shift)
                    stops = r["stops"]
                    out["day_moved"] += r["stats"]["bikes_moved"]
                seg = fd[(fd.step >= bounds[k]) & (fd.step < bounds[k + 1])]
                rep, short = replay_timed(x, inst.C, seg, stops)
                out["FP"] += rep.failed_pickups.sum()
                out["FR"] += rep.failed_returns.sum()
                out["pick_short"] += short
                x = rep.set_index("station_id").end.reindex(inst.index).fillna(x)
            out["objective"] = (config.E_FAILED_PICKUP * out["FP"] + config.F_FAILED_RETURN * out["FR"]
                                + config.LAMBDA_PER_BIKE * (out["night_moved"] + out["day_moved"]))
            out["secs"] = round(time.time() - t0, 1)
            rows.append(out)
            print(f"  {pol} mu={mu:g}: objective {out['objective']:,.0f}  moved {out['night_moved']}+{out['day_moved']}"
                  f"  {out['secs']}s", flush=True)
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mu", type=float, nargs="+", default=[1.0])
    ap.add_argument("--policies", nargs="+", default=list(SCHEDULES))
    ap.add_argument("--tries", type=int, default=config.ROUTING_TRIES)
    ap.add_argument("--tuning-only", action="store_true")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    flows = load_flows(day=True)
    nights = pd.read_parquet(config.OUT / "night_inventory.parquet", columns=["date"])
    logged = set(pd.to_datetime(nights.date).dt.date) & set(flows.date)
    pool = config.TUNING_DAYS + ([] if a.tuning_only else config.TEST_DAYS)
    days = [d for d in sorted(pool) if d in logged]
    rows, net = [], None
    for d in days:
        print(d, flush=True)
        if net is None:
            net = routing.network(lp.instance(d, ols(d)).index)
        rows += run_day(d, flows, a.policies, a.mu, a.tries, net)
    t = pd.DataFrame(rows)
    config.RESULTS.mkdir(exist_ok=True)
    t.to_csv(config.RESULTS / f"adp_runs{a.tag}.csv", index=False)
    g = t.groupby(["role", "policy", "mu"], sort=False).agg(
        days=("date", "nunique"), FP=("FP", "sum"), FR=("FR", "sum"), night_moved=("night_moved", "sum"),
        day_moved=("day_moved", "sum"), objective=("objective", "sum")).reset_index()
    g.to_csv(config.RESULTS / f"adp_table{a.tag}.csv", index=False)
    print(g.round(0).to_string(index=False))
