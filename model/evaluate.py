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
    step = step.reshape(len(ids), STEPS)
    x = start.reindex(ids).to_numpy(float)
    c = cap.reindex(ids).to_numpy(float)
    fp = np.zeros(len(ids))
    fr = np.zeros(len(ids))
    for k in range(STEPS):
        x = x + step[:, k]
        fp += np.maximum(-x, 0)
        fr += np.maximum(x - c, 0)
        x = np.clip(x, 0, c)
    return pd.DataFrame({"station_id": ids, "failed_pickups": fp, "failed_returns": fr})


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
