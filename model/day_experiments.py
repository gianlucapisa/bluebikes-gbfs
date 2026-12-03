"""Full-day experiment for the two-stage model (PLAN.md Phase 3b): night shift + midday shift, 06-24.

For every logged tuning/test day, each policy is replayed through the real day (5-minute log flows,
van moves removed, hidden demand added; evaluate.replay):
  1. Night: targets from the policy, routed (00-06, 4 vans); 06:00 start = obs06 + (reached - b).
  2. Replay 06-12 -> the real inventory at 12:00.
  3. Midday (if the policy has one): knowing the 12:00 inventory, choose 12:00 targets that minimise
     lambda x moves + expected 12-24 failures over all past weekdays (stochastic.solve_curve with the
     budget M2), route them with the same 6-hour shift as the night (12-18) from the depot. Each stop takes
     effect in the replay at the time the van leaves it (replay_timed).
  4. Replay 12-24.

Policies:
    bluebikes            no van moves all day (the logged 06:00 inventory)
    slp / slp+mid        stochastic LP for the morning only (model/stochastic.py), without / with midday
    lp_k0 / lp_k1(+mid)  deterministic LP (k = 0, forecast only) / robust LP (k = 1), optionally + midday
    twostage / +mid      two-stage night plan (model/twostage.py, extensive form), without / with midday
The comparisons: value of the midday shift (X vs X+mid), value of planning the night with the midday
recourse in mind (twostage+mid vs slp+mid).

Usage (from the repo root):
    python -m model.day_experiments --tuning-only --tau 1 2 3     # choose tau
    python -m model.day_experiments                                # all days, config tau
"""
import argparse
import time
from datetime import date

import numpy as np
import pandas as pd

from model import config, evaluate, lp, routing, stochastic, twostage
from model import scenarios as sc
from model.forecast import ols
from model.log_flows import load as load_flows

STEP_MID = (config.MIDDAY - config.DAY[0]) * 60 // config.STEP_MIN      # 72


def evening_curves(inst: pd.DataFrame, mean_path: bool = False) -> np.ndarray:
    """Expected 12-24 failure cost per station for every 12:00 start (all past weekdays), shape (N, X+1).
    mean_path=True: the cost of the single average evening (deterministic version)."""
    z = twostage.load_day()
    pos = z["ids"].get_indexer(inst.index)
    step = (z["R"] - z["P"])[:, :, STEP_MID:]
    step = np.where(pos[None, :, None] >= 0, step[:, np.maximum(pos, 0), :], 0.0).astype(np.float32)
    if mean_path:
        step = step.mean(axis=0, keepdims=True)
    fp, fr = sc.cost_curves(step, inst.C.to_numpy())
    return (config.E_FAILED_PICKUP * fp + config.F_FAILED_RETURN * fr).mean(axis=0)


def midday(x12: pd.Series, inst: pd.DataFrame, G: np.ndarray, net, tries: int) -> tuple[pd.Series, dict]:
    """Plan and route the midday shift from the real 12:00 inventory. Returns moves per station and stats."""
    b = x12.round().astype(int).clip(lower=0, upper=inst.C).to_numpy()
    C = inst.C.to_numpy(int)
    y, _ = stochastic.solve_curve(G, b, C, config.LAMBDA_PER_BIKE, M=twostage.M2)
    sol = pd.DataFrame({"b": b, "C": C, "y": y, "f": 0.0, "s": 0.0, "lo": 0.0, "hi": 0.0}, index=inst.index)
    sol["move"] = sol.y - sol.b
    sol.attrs.update(G=G, lam=config.LAMBDA_PER_BIKE)
    res = routing.route(sol, net, tries=tries, score_fn=stochastic.score_fn(sol), shift=config.MIDDAY_SHIFT_MIN)
    routing.check(res, sol, shift=config.MIDDAY_SHIFT_MIN)
    return res["stops"], {"midday_moved": res["stats"]["bikes_moved"], "midday_asked": int(np.abs(sol.move).sum() // 2)}


def replay_timed(start: pd.Series, cap: pd.Series, flows: pd.DataFrame, stops: pd.DataFrame | None) -> tuple[pd.DataFrame, int]:
    """Like evaluate.replay, but van stops take effect in the 5-minute step the van leaves the station
    (minutes since 12:00). A pickup can only take the bikes that are there; the shortfall is returned."""
    f = flows[flows.station_id.isin(start.index)].sort_values(["station_id", "step"])
    ids = pd.Index(f.station_id.unique())
    step = (f.delta.to_numpy(float) - f.extra_pickups.to_numpy() + f.extra_returns.to_numpy())
    T = len(f) // len(ids)
    step = step.reshape(len(ids), T)
    inj = np.zeros_like(step)
    if stops is not None:
        s = stops[stops.action != "depot"]
        k = np.minimum((s.leave_min.to_numpy() // config.STEP_MIN).astype(int), T - 1)
        np.add.at(inj, (ids.get_indexer(s.station_id), k), s.bikes.to_numpy(float))
    x = start.reindex(ids).to_numpy(float)
    c = cap.reindex(ids).to_numpy(float)
    fp, fr, short = np.zeros(len(ids)), np.zeros(len(ids)), 0.0
    for t in range(T):
        take = np.minimum(-np.minimum(inj[:, t], 0), x)          # van pickups limited to what is there
        short += (-np.minimum(inj[:, t], 0) - take).sum()
        x = np.minimum(x - take + np.maximum(inj[:, t], 0), c)   # drops (never above capacity)
        x = x + step[:, t]
        fp += np.maximum(-x, 0)
        fr += np.maximum(x - c, 0)
        x = np.clip(x, 0, c)
    return pd.DataFrame({"station_id": ids, "failed_pickups": fp, "failed_returns": fr, "end": x}), int(round(short))


def run_day(d: date, flows: pd.DataFrame, policies: list[str], taus: list[float], tries: int, net=None) -> list[dict]:
    inst = lp.instance(d, ols(d))
    fd = flows[flows.date == d]
    morning, evening = fd[fd.step < STEP_MID], fd[fd.step >= STEP_MID]
    net = net if net is not None else routing.network(inst.index)
    G_eve = evening_curves(inst)
    G_eve_mean = evening_curves(inst, mean_path=True) if any(p.startswith("twostage_ev") for p in policies) else None
    nights = {"bluebikes": None}
    if any(p.startswith("slp") for p in policies):
        sol = stochastic.solve(inst, stochastic.scenario_set(config.SLP_WINDOW))
        nights["slp"] = routing.route(sol, net, tries=tries, score_fn=stochastic.score_fn(sol))
    for k in sorted({p.replace("+mid", "")[4:] for p in policies if p.startswith("lp_k")}):   # lp_k0 = deterministic LP
        nights[f"lp_k{k}"] = routing.route(lp.solve(inst, k=float(k), M=None), net, tries=tries)
    extra = {}
    two = [p for p in policies if p.startswith("twostage")]
    if two:
        scen = twostage.day_scenarios(inst)
        mu, sigma = twostage.morning_moments(inst, scen)
        variants = []
        if any(not p.startswith("twostage_ev") for p in two):
            variants += [(f"twostage_t{tau:g}", scen, tau) for tau in taus]
        if any(p.startswith("twostage_ev") for p in two):    # deterministic: the average day as one scenario
            mean_scen = {"P": scen["P"].mean(axis=0, keepdims=True), "R": scen["R"].mean(axis=0, keepdims=True)}
            variants += [(f"twostage_ev_t{tau:g}", mean_scen, tau) for tau in taus]
        for key, sc_use, tau in variants:
            t0 = time.time()
            ef = twostage.extensive(inst, sc_use, mu, sigma, tau)
            y = twostage.round_y(ef["y"], inst)
            sol = inst[["b", "C"]].assign(y=y, f=0.0, s=0.0, lo=0.0, hi=0.0)
            sol["move"] = sol.y - sol.b
            target = sol.y.to_numpy()
            nights[key] = routing.route(
                sol, net, tries=tries, score_fn=lambda reached, moved, t=target: -np.abs(reached - t).sum())
            extra[key] = {"lp_secs": round(time.time() - t0, 1), "night_asked": int(np.abs(sol.move).sum() // 2)}
    rows = []
    for pol in policies:
        if pol.startswith("twostage_ev"):
            names = [pol.replace("twostage_ev", f"twostage_ev_t{t:g}") for t in taus]
        elif pol.startswith("twostage"):
            names = [pol.replace("twostage", f"twostage_t{t:g}") for t in taus]
        else:
            names = [pol]
        for name in names:
            base = name.replace("+mid", "")
            res = nights[base]
            reached = None if res is None else res["reached"]
            start = evaluate.start_inventory(inst, reached)
            m = evaluate.replay(start, inst.C, morning)
            x12 = m.set_index("station_id").end.reindex(inst.index).fillna(start)
            out = {"date": d, "role": "tuning" if d in config.TUNING_DAYS else "test", "policy": name,
                   "night_moved": 0 if res is None else res["stats"]["bikes_moved"], **extra.get(base, {})}
            stops = None
            if name.endswith("+mid"):
                stops, st = midday(x12, inst, G_eve_mean if base.startswith("twostage_ev") else G_eve, net, tries)
                out.update(st)
            ev, short = replay_timed(x12, inst.C, evening, stops)
            out["midday_pick_short"] = short
            out.update(FP_morning=m.failed_pickups.sum(), FR_morning=m.failed_returns.sum(),
                       FP_evening=ev.failed_pickups.sum(), FR_evening=ev.failed_returns.sum())
            rows.append(out)
    return rows


def table(t: pd.DataFrame) -> pd.DataFrame:
    e, f = config.E_FAILED_PICKUP, config.F_FAILED_RETURN
    t = t.assign(midday_moved=t.get("midday_moved", 0)).fillna({"midday_moved": 0})
    g = t.groupby(["role", "policy"], sort=False).agg(
        days=("date", "nunique"), FP_morning=("FP_morning", "sum"), FR_morning=("FR_morning", "sum"),
        FP_evening=("FP_evening", "sum"), FR_evening=("FR_evening", "sum"),
        night_moved=("night_moved", "sum"), midday_moved=("midday_moved", "sum")).reset_index()
    g["cost_morning"] = e * g.FP_morning + f * g.FR_morning
    g["cost_evening"] = e * g.FP_evening + f * g.FR_evening
    g["failure_cost"] = g.cost_morning + g.cost_evening
    bb = g[g.policy == "bluebikes"].set_index("role").failure_cost
    g["vs_bluebikes"] = 1 - g.failure_cost / g.role.map(bb)
    g["total_cost"] = g.failure_cost + config.LAMBDA_PER_BIKE * (g.night_moved + g.midday_moved)
    return g.round(3)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tau", type=float, nargs="+", default=[twostage.TAU])
    ap.add_argument("--tries", type=int, default=config.ROUTING_TRIES)
    ap.add_argument("--tuning-only", action="store_true")
    ap.add_argument("--policies", nargs="+",
                    default=["bluebikes", "slp", "slp+mid", "lp_k1+mid", "twostage", "twostage+mid"])
    ap.add_argument("--tag", default="")
    ap.add_argument("--weeks", type=int, default=None, help="full-day scenarios from the last N weeks only")
    a = ap.parse_args()
    if a.weeks:
        twostage.DAY_WEEKS = a.weeks
    flows = load_flows(day=True)
    nights_tbl = pd.read_parquet(config.OUT / "night_inventory.parquet", columns=["date"])
    logged = set(pd.to_datetime(nights_tbl.date).dt.date) & set(flows.date)
    pool = config.TUNING_DAYS + ([] if a.tuning_only else config.TEST_DAYS)
    days = [d for d in sorted(pool) if d in logged]
    rows, net = [], None
    for d in days:
        t0 = time.time()
        if net is None:
            net = routing.network(lp.instance(d, ols(d)).index)
        rows += run_day(d, flows, a.policies, a.tau, a.tries, net)
        print(f"{d}  {time.time() - t0:.0f}s", flush=True)
    t = pd.DataFrame(rows)
    config.RESULTS.mkdir(exist_ok=True)
    t.to_csv(config.RESULTS / f"day_runs{a.tag}.csv", index=False)
    g = table(t)
    g.to_csv(config.RESULTS / f"day_table{a.tag}.csv", index=False)
    print(g.to_string(index=False))
