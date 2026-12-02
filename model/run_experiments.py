"""All policies x all logged tuning/test mornings -> results/ (PLAN.md 5.5, checklist Phase 1).

Policies, every one replayed through the same 06-10 morning with hidden demand (D16, D23):
    bluebikes     benchmark (i): the 06:00 inventory we logged, no overnight moves
    greedy        benchmark (ii): top GREEDY_TOP_N fill/empty rule, routed (D14)
    lp_k{k}       our robust LP (no bike budget, 11-29) at each k in --k, routed; forecast = hybrid OLS
    slp           scenario (stochastic) LP on past mornings (model/stochastic.py), routed with its own score
                  (--forecast baseline: the 8-week average)
    hindsight     knows the morning; best 06:00 inventory moving as many bikes as lp_k{config.K} did (14.3)
All routed policies use the same vans, shift and heuristic (routing.route, ROUTING_TRIES plans).

Outputs:
    results/runs.csv               one row per morning x policy (failures, cost, van stats)
    results/main_table.csv         totals per policy over the test mornings (and the tuning mornings)
    results/station_failures.parquet   failures per station x morning x policy (for breakdowns, 5.5)

Usage (from the repo root):
    python -m model.run_experiments                  # k in {0, 1, 2}, 1,000 routing plans
    python -m model.run_experiments --k 1 --tries 200
"""
import argparse
import time
from datetime import date

import pandas as pd

from model import config, evaluate, lp, routing, stochastic
from model.benchmarks import greedy_targets
from model.forecast import baseline, ols
from model.log_flows import load as load_flows


def run(days: list[date], ks: list[float], tries: int, forecast: str = "ols",
        slp_windows: tuple = (config.SLP_WINDOW,)) -> tuple[pd.DataFrame, pd.DataFrame]:
    flows = load_flows()
    scen = {w: stochastic.scenario_set(w) for w in slp_windows}
    base = baseline(days[0])                 # 8-week average: greedy's ranking (D14), and the LP if forecast = baseline
    net, runs, fails = None, [], []

    def record(d, policy, start, inst, fd, stats):
        f = evaluate.replay(start, inst.C, fd)
        s = evaluate.score(f, stats.get("bikes_moved", 0))
        runs.append({"date": d, "role": "tuning" if d in config.TUNING_DAYS else "test", "policy": policy,
                     **s, **{k: v for k, v in stats.items() if k != "bikes_moved"}})
        fails.append(f.assign(date=d, policy=policy))

    for d in days:
        t0 = time.time()
        inst = lp.instance(d, base)
        inst_lp = lp.instance(d, ols(d)) if forecast == "ols" else inst
        fd = flows[flows.date == d]
        record(d, "bluebikes", evaluate.start_inventory(inst), inst, fd, {"bikes_moved": 0})

        plans = [("greedy", greedy_targets(inst))] + [(f"lp_k{k:g}", lp.solve(inst_lp, k=k, M=None)) for k in ks]
        plans += [("slp" if len(scen) == 1 else f"slp_{w}", stochastic.solve(inst_lp, s)) for w, s in scen.items()]
        moved_main = None
        for name, sol in plans:
            net = net if net is not None and net.ids.equals(sol.index) else routing.network(sol.index)
            res = routing.route(sol, net, tries=tries, score_fn=stochastic.score_fn(sol) if "G" in sol.attrs else None)
            routing.check(res, sol)
            st = res["stats"]
            record(d, name, evaluate.start_inventory(inst, res["reached"]), inst, fd,
                   {k: st[k] for k in ("bikes_moved", "bikes_asked", "share_delivered", "stations_visited",
                                       "stops", "forced_drops", "van_minutes")})
            if name == f"lp_k{config.K:g}":
                moved_main = st["bikes_moved"]
        if moved_main is not None:
            record(d, "hindsight", evaluate.hindsight(inst, fd, moved_main), inst, fd, {"bikes_moved": moved_main})
        print(f"{d}  {time.time() - t0:.0f}s", flush=True)
    return pd.DataFrame(runs), pd.concat(fails, ignore_index=True)


def main_table(runs: pd.DataFrame) -> pd.DataFrame:
    order = list(dict.fromkeys(runs.policy))
    t = runs.groupby(["role", "policy"]).agg(
        mornings=("date", "nunique"), failed_pickups=("failed_pickups", "sum"),
        failed_returns=("failed_returns", "sum"), bikes_moved=("bikes_moved", "sum"), cost=("cost", "sum"),
        share_delivered=("share_delivered", "mean"), van_minutes=("van_minutes", "sum")).reset_index()
    t["failure_cost"] = config.E_FAILED_PICKUP * t.failed_pickups + config.F_FAILED_RETURN * t.failed_returns
    bb = t[t.policy == "bluebikes"].set_index("role").failure_cost
    t["failure_cost_vs_bluebikes"] = 1 - t.failure_cost / t.role.map(bb)
    t["policy"] = pd.Categorical(t.policy, order)
    t = t.sort_values(["role", "policy"], ascending=[True, True]).round(3)
    return t[["role", "policy", "mornings", "failed_pickups", "failed_returns", "failure_cost",
              "failure_cost_vs_bluebikes", "bikes_moved", "cost", "share_delivered", "van_minutes"]]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=float, nargs="+", default=[0] + config.K_CANDIDATES)
    ap.add_argument("--tries", type=int, default=config.ROUTING_TRIES)
    ap.add_argument("--forecast", choices=["ols", "baseline"], default="ols")
    ap.add_argument("--distances", choices=["osrm", "straight"], default=config.DISTANCES)
    ap.add_argument("--tag", default="", help="suffix for the output files, e.g. _straight")
    ap.add_argument("--slp-window", nargs="+", default=[config.SLP_WINDOW], choices=list(stochastic.WINDOWS))
    ap.add_argument("--tuning-only", action="store_true")
    a = ap.parse_args()
    config.DISTANCES = a.distances
    nights = pd.read_parquet(config.OUT / "night_inventory.parquet", columns=["date"])
    logged = set(pd.to_datetime(nights.date).dt.date) & set(load_flows().date)
    days = [d for d in sorted(config.TUNING_DAYS + ([] if a.tuning_only else config.TEST_DAYS)) if d in logged]
    runs, fails = run(days, a.k, a.tries, a.forecast, tuple(a.slp_window))
    config.RESULTS.mkdir(exist_ok=True)
    runs.to_csv(config.RESULTS / f"runs{a.tag}.csv", index=False)
    fails.round(3).to_parquet(config.RESULTS / f"station_failures{a.tag}.parquet", index=False)
    t = main_table(runs)
    t.to_csv(config.RESULTS / f"main_table{a.tag}.csv", index=False)
    print(t.to_string(index=False))
