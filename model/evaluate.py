"""Replay a real 06-10 morning from a policy's starting inventory (PLAN.md 5.2, 5.3, 5.4).

Per station, from x = start_i, for each of the 48 cleaned 5-minute steps:
    x <- x + delta - extra_pickups + extra_returns     (extras only if hidden=True, D23)
    x < 0   -> failed pickups += -x, x = 0
    x > C_i -> failed returns += x - C_i, x = C_i
C_i = usable capacity that night = bikes + free docks at 02:00.
With hidden demand, failures are expected counts (fractions are fine).

Usage (from the repo root):  python -m model.evaluate    # sanity check + benchmark (i)
"""
from datetime import date

import numpy as np
import pandas as pd

from model import config
from model.log_flows import STEPS
from model.log_flows import load as load_flows


def night(d: date) -> pd.DataFrame:
    """b_i (bikes 02:00), C_i (bikes + free docks 02:00), obs06_i, indexed by station_id."""
    n = pd.read_parquet(config.OUT / "night_inventory.parquet")
    n = n[pd.to_datetime(n.date).dt.date == d].set_index("station_id")
    out = pd.DataFrame({"b": n.bikes_02, "C": n.bikes_02 + n.docks_02, "obs06": n.bikes_06})
    return out.dropna().astype(int)


def start_inventory(nt: pd.DataFrame, reached: pd.Series | None = None) -> pd.Series:
    """start_i = clip(obs06 + (reached - b), 0, C). reached=None means no van moves (benchmark i)."""
    moved = 0 if reached is None else reached.reindex(nt.index).fillna(nt.b) - nt.b
    return (nt.obs06 + moved).clip(lower=0, upper=nt.C)


def replay(start: pd.Series, cap: pd.Series, flows: pd.DataFrame, hidden: bool = True) -> pd.DataFrame:
    """Failed pickups/returns per station for one morning. flows = log_flows rows of that morning."""
    f = flows[flows.station_id.isin(start.index)].sort_values(["station_id", "step"])
    ids = f.station_id.unique()
    step = f.delta.to_numpy(float)
    if hidden:
        step = step - f.extra_pickups.to_numpy() + f.extra_returns.to_numpy()
    T = len(f) // len(ids)                          # 48 steps for 06-10, more for longer windows
    step = step.reshape(len(ids), T)
    x = start.reindex(ids).to_numpy(float)
    c = cap.reindex(ids).to_numpy(float)
    fp = np.zeros(len(ids))
    fr = np.zeros(len(ids))
    for k in range(T):
        x = x + step[:, k]
        fp += np.maximum(-x, 0)
        fr += np.maximum(x - c, 0)
        x = np.clip(x, 0, c)
    return pd.DataFrame({"station_id": ids, "failed_pickups": fp, "failed_returns": fr, "end": x})


def cost_curves(nt: pd.DataFrame, flows: pd.DataFrame, hidden: bool = True):
    """FP(x), FR(x) per station for every 06:00 start x = 0..max C (PLAN.md 14.3). Rows follow nt.index."""
    f = flows[flows.station_id.isin(nt.index)].sort_values(["station_id", "step"])
    ids = pd.Index(f.station_id.unique())
    step = f.delta.to_numpy(float)
    if hidden:
        step = step - f.extra_pickups.to_numpy() + f.extra_returns.to_numpy()
    step = step.reshape(len(ids), STEPS)
    c = nt.C.reindex(ids).to_numpy(float)[:, None]
    xs = np.arange(int(nt.C.max()) + 1, dtype=float)
    x = np.broadcast_to(xs, (len(ids), len(xs))).copy()
    fp = np.zeros_like(x)
    fr = np.zeros_like(x)
    for k in range(STEPS):
        x = x + step[:, k:k + 1]
        fp += np.maximum(-x, 0)
        fr += np.maximum(x - c, 0)
        x = np.clip(x, 0, c)
    return ids, fp, fr


def hindsight(nt: pd.DataFrame, flows: pd.DataFrame, budget: int, e: float = config.E_FAILED_PICKUP,
              cost_f: float = config.F_FAILED_RETURN) -> pd.Series:
    """Best 06:00 inventory knowing the morning, moving at most `budget` bikes (PLAN.md 14.3).

    Start from obs06 clipped to [0, C]; move one bike at a time from the station that loses least to the
    station that gains most, while that lowers e*FP + f*FR. Cost(x) is convex per station, so this is exact
    for the budget. Returns the 06:00 start per station (feed it to replay directly, not start_inventory).
    """
    ids, fp, fr = cost_curves(nt, flows)
    C = nt.C.reindex(ids).to_numpy(int)
    cost = e * fp + cost_f * fr
    cost[np.arange(cost.shape[1])[None, :] > C[:, None]] = np.inf       # above capacity: not allowed
    x = nt.obs06.reindex(ids).clip(lower=0, upper=nt.C.reindex(ids)).to_numpy(int).copy()
    rows = np.arange(len(ids))
    pad = np.hstack([cost, np.full((len(ids), 1), np.inf)])               # x + 1 past max C
    for _ in range(budget):
        gain = cost[rows, x] - pad[rows, x + 1]                           # adding one bike at i
        loss = np.where(x > 0, cost[rows, np.maximum(x - 1, 0)] - cost[rows, x], np.inf)   # removing one at j
        i, j = int(np.argmax(gain)), int(np.argmin(loss))
        if i == j:                                                        # same station: take the next best giver
            loss[j] = np.inf
            j = int(np.argmin(loss))
        if gain[i] - loss[j] <= 1e-9:
            break
        x[i] += 1
        x[j] -= 1
    return pd.Series(x, index=ids, name="start")


def score(fails: pd.DataFrame, moved: float = 0.0) -> dict:
    fp, fr = fails.failed_pickups.sum(), fails.failed_returns.sum()
    cost = config.E_FAILED_PICKUP * fp + config.F_FAILED_RETURN * fr + config.LAMBDA_PER_BIKE * moved
    return {"failed_pickups": round(fp, 1), "failed_returns": round(fr, 1), "bikes_moved": moved, "cost": round(cost, 1)}


if __name__ == "__main__":
    flows = load_flows()
    days = [d for d in sorted(config.TUNING_DAYS + config.TEST_DAYS) if d in set(flows.date)]
    rows = []
    for d in days:
        nt = night(d)
        fd = flows[flows.date == d]
        start = start_inventory(nt)
        raw = score(replay(start, nt.C, fd, hidden=False))
        hid = score(replay(start, nt.C, fd, hidden=True))
        rows.append({"date": d, "role": "tuning" if d in config.TUNING_DAYS else "test",
                     "no_hidden_FP": raw["failed_pickups"], "no_hidden_FR": raw["failed_returns"],
                     "FP": hid["failed_pickups"], "FR": hid["failed_returns"], "cost": hid["cost"]})
    t = pd.DataFrame(rows)
    print("Benchmark (i) = Bluebikes' real 06:00 inventory")
    print(t.to_string(index=False))
    test = t[t.role == "test"]
    print(f"\nTest mornings ({len(test)}): FP {test.FP.sum():.0f}, FR {test.FR.sum():.0f}; "
          f"without hidden demand FP {test.no_hidden_FP.sum():.0f}, FR {test.no_hidden_FR.sum():.0f}")
