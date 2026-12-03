"""Does the robust plan fail less badly? Tail metrics and a forecast-error stress test (PLAN.md Phase 3b).

The robust models are not built to win on the average; they are built to limit the damage when the forecast
is wrong. Two out-of-sample checks on the real mornings 06-10 (tuning + test days):

1. Real mornings: per-day cost spread (worst day, std), share of station-mornings with any failure, and
   the station-level tail (P95 / max failure cost per station-morning).
2. Stress test: each routed plan is replayed on the real morning with an extra forecast error per station,
   net outflow + s_i z_i sigma, z_i ~ N(0, 1), spread evenly over the 48 steps, 100 draws per day per
   sigma in {0, 0.5, 1, 1.5, 2}. Reported: mean, P95 and CVaR95 (mean of the worst 5%) of the morning cost.

Usage (from the repo root):
    python -m model.robustness
"""
import argparse
import time

import numpy as np
import pandas as pd

from model import config, evaluate, lp, routing, socp, stochastic
from model.forecast import ols
from model.log_flows import load as load_flows

POLICIES = ["lp_k0", "lp_k1", "slp", "socp_t0.25", "socp_t0.5"]
SIGMAS = [0.0, 0.5, 1.0, 1.5, 2.0]
DRAWS = 100


def plans(inst, scen):
    out = {"lp_k0": (lp.solve(inst, k=0, M=None), None), "lp_k1": (lp.solve(inst, k=1, M=None), None)}
    sl = stochastic.solve(inst, scen)
    out["slp"] = (sl, stochastic.score_fn(sl))
    for tau in (0.25, 0.5):
        so = socp.solve(inst, tau, M=None)
        out[f"socp_t{tau:g}"] = (so, socp.score_fn(so, inst))
    return out


def steps(fm: pd.DataFrame, ids: pd.Index) -> np.ndarray:
    f = fm[fm.station_id.isin(ids)].sort_values(["station_id", "step"])
    sid = pd.Index(f.station_id.unique())
    st = (f.delta.to_numpy(float) - f.extra_pickups.to_numpy() + f.extra_returns.to_numpy()).reshape(len(sid), -1)
    return pd.DataFrame(st, index=sid).reindex(ids).fillna(0.0).to_numpy()


def replay_batch(x0, C, st, extra):
    """x0, C (N,), st (N, T), extra (D, N) net outflow added evenly over T. Returns cost (D, N)."""
    T = st.shape[1]
    x = np.broadcast_to(x0, extra.shape).copy()
    cost = np.zeros_like(x)
    for t in range(T):
        x += st[None, :, t] - extra / T
        cost += config.E_FAILED_PICKUP * np.maximum(-x, 0) + config.F_FAILED_RETURN * np.maximum(x - C, 0)
        np.clip(x, 0, C, out=x)
    return cost


def main(tries: int):
    morning = load_flows()
    nights = pd.read_parquet(config.OUT / "night_inventory.parquet", columns=["date"])
    logged = set(pd.to_datetime(nights.date).dt.date) & set(morning.date)
    days = [d for d in sorted(config.TUNING_DAYS + config.TEST_DAYS) if d in logged]
    scen = stochastic.scenario_set(config.SLP_WINDOW)
    rng = np.random.default_rng(config.SEED)
    station_rows, stress_rows, net = [], [], None
    for d in days:
        t0 = time.time()
        inst = lp.instance(d, ols(d))
        net = net if net is not None else routing.network(inst.index)
        C, s = inst.C.to_numpy(float), inst.s.to_numpy(float)
        st = steps(morning[morning.date == d], inst.index)
        Z = rng.standard_normal((DRAWS, len(inst)))                       # same draws for every policy
        role = "tuning" if d in config.TUNING_DAYS else "test"
        for name, (sol, sfn) in plans(inst, scen).items():
            res = routing.route(sol, net, tries=tries, score_fn=sfn)
            x0 = evaluate.start_inventory(inst, res["reached"]).to_numpy(float)
            moved = res["stats"]["bikes_moved"]
            real = replay_batch(x0, C, st, np.zeros((1, len(inst))))[0]
            station_rows.append(pd.DataFrame({"date": d, "role": role, "policy": name, "station_id": inst.index,
                                              "cost": real, "moved_day": moved}))
            for sig in SIGMAS:
                c = replay_batch(x0, C, st, Z * s * sig).sum(axis=1) + config.LAMBDA_PER_BIKE * moved
                stress_rows.append(pd.DataFrame({"date": d, "role": role, "policy": name, "sigma": sig,
                                                 "draw": np.arange(DRAWS), "cost": c}))
        print(f"{d}  {time.time() - t0:.0f}s", flush=True)
    stn = pd.concat(station_rows, ignore_index=True)
    stress = pd.concat(stress_rows, ignore_index=True)
    stn.to_parquet(config.RESULTS / "robust_station_costs.parquet")
    stress.to_parquet(config.RESULTS / "robust_stress.parquet")

    # 1. real mornings
    day = stn.groupby(["role", "policy", "date"]).agg(fail=("cost", "sum"), moved=("moved_day", "first")).reset_index()
    day["obj"] = day.fail + config.LAMBDA_PER_BIKE * day.moved
    real = day.groupby(["role", "policy"], sort=False).agg(obj_mean=("obj", "mean"), obj_worst_day=("obj", "max"),
                                                          obj_std=("obj", "std")).reset_index()
    st_tail = stn.groupby(["role", "policy"], sort=False).cost.agg(
        share_failing=lambda c: (c > 0.5).mean(), p95=lambda c: c.quantile(0.95), p99=lambda c: c.quantile(0.99),
        worst_station=lambda c: c.max()).reset_index()
    real = real.merge(st_tail, on=["role", "policy"])
    real.to_csv(config.RESULTS / "robust_real.csv", index=False)

    # 2. stress test (pooled draws x days)
    def cvar(c, a=0.95):
        q = np.quantile(c, a)
        return c[c >= q].mean()
    g = stress.groupby(["role", "policy", "sigma"], sort=False).cost
    tab = pd.DataFrame({"mean": g.mean(), "p95": g.quantile(0.95), "cvar95": g.apply(lambda c: cvar(c.to_numpy()))}).reset_index()
    tab.to_csv(config.RESULTS / "robust_stress.csv", index=False)
    with pd.option_context("display.width", 200):
        print(real.round(1).to_string(index=False))
        print(tab[tab.role == "test"].pivot(index="policy", columns="sigma", values=["mean", "cvar95"]).round(0).to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tries", type=int, default=config.ROUTING_TRIES)
    main(ap.parse_args().tries)
