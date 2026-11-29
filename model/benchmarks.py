"""Benchmarks (PLAN.md 4.7, D14, D16).

(i) Bluebikes: the 06:00 inventory we logged (no overnight van moves, Section 7.2), so reached = b.
(ii) Greedy (top 50, D14): rank stations by the 8-week-average net outflow f. The GREEDY_TOP_N largest outflows
     go to full (C), the GREEDY_TOP_N largest inflows go to 0, everything else stays at b. The
     bike total must balance: if the bikes freed don't fill the outflow stations, fill the most
     extreme first; if they are more than needed, empty the most extreme inflow stations first.
     Routed with the same heuristic, van fleet and shift as our plan (routing.route).

Usage (from the repo root):
    python -m model.benchmarks                  # greedy on every logged morning, vs Bluebikes
    python -m model.benchmarks --date 2026-11-17 --tries 200
"""
import argparse
from datetime import date

import numpy as np
import pandas as pd

from model import config


def greedy_targets(inst: pd.DataFrame, top_n: int = config.GREEDY_TOP_N, k: float = config.K) -> pd.DataFrame:
    """Greedy targets y per station. inst: columns b, C, f, s. Output has the columns routing.route needs."""
    b, C = inst.b.astype(int), inst.C.astype(int)
    fill = inst.f.sort_values(ascending=False, kind="stable").index[:top_n]   # most extreme outflow first
    empty = inst.f.sort_values(kind="stable").index[:top_n]                  # most extreme inflow first
    need = (C[fill] - b[fill]).clip(lower=0)      # bikes each outflow station is missing
    free = b[empty]                               # bikes each inflow station can give
    y = b.copy()
    take = min(need.sum(), free.sum())            # bikes actually moved
    for ids, amt, sign in ((fill, need, 1), (empty, free, -1)):
        left = take
        for i in ids:                             # most extreme first until the balance runs out
            a = int(min(amt[i], left))
            y[i] += sign * a
            left -= a
    out = inst[["b", "C", "f", "s"]].copy()
    out["lo"], out["hi"] = inst.f - k * inst.s, inst.f + k * inst.s   # only used to score routing plans
    out["y"] = y
    out["move"] = out.y - out.b
    assert out.y.sum() == out.b.sum() and out.y.between(0, out.C).all()
    out.attrs.update(policy="greedy", bikes_moved=int(take))
    return out


if __name__ == "__main__":
    from model import evaluate, lp, routing
    from model.forecast import baseline
    from model.log_flows import load as load_flows

    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--tries", type=int, default=config.ROUTING_TRIES)
    a = ap.parse_args()
    flows = load_flows()
    days = [date.fromisoformat(a.date)] if a.date else \
        [d for d in sorted(config.TUNING_DAYS + config.TEST_DAYS) if d in set(flows.date)]
    fc = baseline(days[0])
    net, rows = None, []
    for d in days:
        inst = lp.instance(d, fc)
        sol = greedy_targets(inst)
        net = net if net is not None and net.ids.equals(sol.index) else routing.network(sol.index)
        res = routing.route(sol, net, tries=a.tries)
        routing.check(res, sol)
        fd = flows[flows.date == d]
        out = {"date": d, "role": "tuning" if d in config.TUNING_DAYS else "test",
               **{k: res["stats"][k] for k in ("bikes_asked", "bikes_moved", "share_delivered", "stations_visited", "forced_drops")}}
        for name, reached in [("bluebikes", None), ("greedy", res["reached"]), ("greedy_perfect", sol.y)]:
            f = evaluate.replay(evaluate.start_inventory(inst, reached), inst.C, fd)
            out[f"{name}_FP"], out[f"{name}_FR"] = round(f.failed_pickups.sum()), round(f.failed_returns.sum())
        rows.append(out)
        print(pd.DataFrame([out]).to_string(index=False, header=len(rows) == 1), flush=True)
    t = pd.DataFrame(rows)
    test = t[t.role == "test"]
    print(f"\ntest mornings ({len(test)}): FP/FR  Bluebikes {test.bluebikes_FP.sum()}/{test.bluebikes_FR.sum()}"
          f"  greedy routed {test.greedy_FP.sum()}/{test.greedy_FR.sum()}"
          f"  greedy perfect vans {test.greedy_perfect_FP.sum()}/{test.greedy_perfect_FR.sum()}")
