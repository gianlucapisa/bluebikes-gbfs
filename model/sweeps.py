"""Sensitivity sweeps, one parameter at a time around the base case (PLAN.md Section 6).

    vans    N_VANS in {2, 4, 6, 8}: ours (LP k = config.K) vs greedy, both routed with that fleet
    e/f     e in {2, 3, 5} with f = 1: ours (the LP and the plan score use the new e)
    lambda  LAMBDA_PER_BIKE in {0.5, 1, 2}: ours
    k       {0, 1, 2}: read from results/runs.csv (run_experiments already has it)
Bluebikes (no van moves) is the same in every sweep. Raw failure counts are the headline (D13); cost
uses the base prices so rows are comparable.

Output: results/sweep_<name>.csv (one row per value x policy x morning) and results/sweeps.csv (test totals).

Usage (from the repo root):
    python -m model.sweeps                     # all sweeps on the test mornings (~25 min)
    python -m model.sweeps --only vans --tries 200
"""
import argparse
import time

import pandas as pd

from model import config, evaluate, lp, routing
from model.benchmarks import greedy_targets
from model.forecast import baseline, ols
from model.log_flows import load as load_flows


def _days(roles=("test",)):
    nights = pd.read_parquet(config.OUT / "night_inventory.parquet", columns=["date"])
    logged = set(pd.to_datetime(nights.date).dt.date) & set(load_flows().date)
    pool = (config.TEST_DAYS if "test" in roles else []) + (config.TUNING_DAYS if "tuning" in roles else [])
    return [d for d in sorted(pool) if d in logged]


def sweep(name: str, values: list, tries: int, days) -> pd.DataFrame:
    flows = load_flows()
    base = baseline(days[0])
    net, rows = None, []
    for d in days:
        t0 = time.time()
        inst = lp.instance(d, base)
        inst_lp = lp.instance(d, ols(d))
        fd = flows[flows.date == d]
        for v in values:
            e = v if name == "e_over_f" else config.E_FAILED_PICKUP
            lam = v if name == "lambda" else config.LAMBDA_PER_BIKE
            vans = v if name == "vans" else config.N_VANS
            plans = [("ours", lp.solve(inst_lp, k=config.K, M=None, e=e, lam=lam))]
            if name == "vans":
                plans.append(("greedy", greedy_targets(inst)))
            for policy, sol in plans:
                net = net if net is not None and net.ids.equals(sol.index) else routing.network(sol.index)
                res = routing.route(sol, net, tries=tries, e=e, lam=lam, n_vans=vans)
                routing.check(res, sol, n_vans=vans)
                f = evaluate.replay(evaluate.start_inventory(inst, res["reached"]), inst.C, fd)
                s = evaluate.score(f, res["stats"]["bikes_moved"])
                rows.append({"sweep": name, "value": v, "policy": policy, "date": d, **s,
                             "share_delivered": res["stats"]["share_delivered"],
                             "van_minutes": res["stats"]["van_minutes"]})
        print(f"{name} {d}  {time.time() - t0:.0f}s", flush=True)
    return pd.DataFrame(rows)


def k_sweep() -> pd.DataFrame:
    r = pd.read_csv(config.RESULTS / "runs.csv")
    r = r[(r.role == "test") & r.policy.str.startswith("lp_k")]
    r = r.assign(sweep="k", value=r.policy.str[4:].astype(float), policy="ours")
    return r[["sweep", "value", "policy", "date", "failed_pickups", "failed_returns", "bikes_moved", "cost",
              "share_delivered", "van_minutes"]]


def totals(all_rows: pd.DataFrame, bluebikes: pd.Series) -> pd.DataFrame:
    t = all_rows.groupby(["sweep", "value", "policy"]).agg(
        mornings=("date", "nunique"), failed_pickups=("failed_pickups", "sum"),
        failed_returns=("failed_returns", "sum"), bikes_moved=("bikes_moved", "sum"),
        share_delivered=("share_delivered", "mean"), van_minutes=("van_minutes", "sum")).reset_index()
    t["failure_cost"] = config.E_FAILED_PICKUP * t.failed_pickups + config.F_FAILED_RETURN * t.failed_returns
    bb = config.E_FAILED_PICKUP * bluebikes.failed_pickups + config.F_FAILED_RETURN * bluebikes.failed_returns
    t["failure_cost_vs_bluebikes"] = 1 - t.failure_cost / bb
    return t.round(3)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["vans", "e_over_f", "lambda", "k"], nargs="+")
    ap.add_argument("--tries", type=int, default=config.ROUTING_TRIES)
    a = ap.parse_args()
    grid = {"vans": config.SWEEPS["N_VANS"], "e_over_f": config.SWEEPS["E_OVER_F"],
            "lambda": config.SWEEPS["LAMBDA_PER_BIKE"]}
    days = _days()
    config.RESULTS.mkdir(exist_ok=True)
    for name in a.only or list(grid) + ["k"]:
        rows = k_sweep() if name == "k" else sweep(name, grid[name], a.tries, days)
        rows.to_csv(config.RESULTS / f"sweep_{name}.csv", index=False)
    parts = [pd.read_csv(p, parse_dates=["date"]) for p in sorted(config.RESULTS.glob("sweep_*.csv"))]
    r = pd.read_csv(config.RESULTS / "runs.csv")
    bb = r[(r.role == "test") & (r.policy == "bluebikes")][["failed_pickups", "failed_returns"]].sum()
    t = totals(pd.concat(parts, ignore_index=True), bb)
    t.to_csv(config.RESULTS / "sweeps.csv", index=False)
    print(f"Bluebikes on the same mornings: FP {bb.failed_pickups:.0f}, FR {bb.failed_returns:.0f}")
    print(t.to_string(index=False))
