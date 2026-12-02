"""Demand scenarios: past weekday mornings from the trips, in 5-minute steps (PLAN.md 14.5, Phase 3b).

One scenario = one past model day (weekday, not a holiday), Nov 2025 -> Oct 2026. For each station and
each of the 48 five-minute steps of 06-10: pickups (trips starting there) and returns (trips ending
there). With config.CENSORING the counts are scaled by the censoring factors of that station and hour
(model/censoring.py), so scenarios are "attempted" demand, like the hidden-demand replay.

Saved to out/scenarios.npz: ids (station_id), dates, P[s, i, t] pickups, R[s, i, t] returns (float32).

cost_curves() gives, per station, the failures of a scenario from every 06:00 start x = 0..C, with the
same rules as the replay (evaluate.py): x <- x + R - P; below 0 = failed pickups, above C = failed
returns. Each curve is convex in x, so averaging over scenarios keeps the stochastic LP an LP.

Usage (from the repo root):  python -m model.scenarios
"""
from datetime import date

import numpy as np
import pandas as pd

from model import config
from model.calendar import is_model_day
from model.log_flows import n_steps, station_list

PATH = config.OUT / "scenarios.npz"
PATH_DAY = config.OUT / "scenarios_day.npz"       # 06-24, for the two-stage model


def build(window=config.MORNING) -> dict:
    STEPS = n_steps(window)
    ids = pd.Index(station_list().station_id)
    st = pd.read_parquet(config.OUT / "stations.parquet")
    short_to_id = dict(zip(st.short_name, st.station_id))
    h0, h1 = window
    acc = {"P": {}, "R": {}}        # date -> array; a day can appear in two monthly files, so add up
    for f in sorted((config.DATA / "trips").glob("*.parquet")):
        t = pd.read_parquet(f, columns=["started_at", "ended_at", "start_short", "end_short"])
        for col, sname, out in (("started_at", "start_short", "P"), ("ended_at", "end_short", "R")):
            ts = t[col]
            keep = (ts.dt.hour >= h0) & (ts.dt.hour < h1)
            x = pd.DataFrame({"date": ts[keep].dt.date,
                              "station_id": t.loc[keep, sname].astype(str).map(short_to_id),
                              "step": ((ts[keep].dt.hour - h0) * 60 + ts[keep].dt.minute) // config.STEP_MIN})
            x = x[x.station_id.isin(ids) & x.date.map(is_model_day)]
            cnt = x.groupby(["date", "station_id", "step"]).size()
            for d, g in cnt.groupby(level=0):
                arr = np.zeros((len(ids), STEPS), np.float32)
                ii = ids.get_indexer(g.index.get_level_values(1))
                arr[ii, g.index.get_level_values(2)] = g.to_numpy()
                acc[out][d] = acc[out].get(d, 0) + arr
    pd_, rd_ = acc["P"], acc["R"]
    dates = sorted(set(pd_) | set(rd_))
    zero = np.zeros((len(ids), STEPS), np.float32)
    Parr = np.stack([pd_.get(d, zero) for d in dates])
    Rarr = np.stack([rd_.get(d, zero) for d in dates])
    if config.CENSORING:
        from model.censoring import factors
        f = factors(window).set_index(["station_id", "hour"])
        hour = h0 + np.arange(STEPS) * config.STEP_MIN // 60
        for name, arr in (("pick_factor", Parr), ("ret_factor", Rarr)):
            F = f[name].unstack("hour").reindex(index=ids, columns=sorted(set(hour))).fillna(1.0)
            arr *= F.to_numpy(np.float32)[:, hour - h0][None, :, :]
    return {"ids": ids.to_numpy(), "dates": np.array(dates, dtype="datetime64[D]"), "P": Parr, "R": Rarr}


def load(start: date | None = None, end: date | None = None, day: bool = False) -> dict:
    z = np.load(PATH_DAY if day else PATH, allow_pickle=True)
    dates = z["dates"].astype("datetime64[D]").astype(object)
    keep = np.array([(start is None or d >= start) and (end is None or d <= end) for d in dates])
    return {"ids": pd.Index(z["ids"]), "dates": dates[keep], "P": z["P"][keep], "R": z["R"][keep]}


def cost_curves(step: np.ndarray, C: np.ndarray, xmax: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """step[s, i, t] = R - P. Returns FP, FR of shape (s, i, x) for starts x = 0..xmax (x > C_i: inf)."""
    xmax = int(C.max()) if xmax is None else xmax
    S, N, T = step.shape
    xs = np.arange(xmax + 1, dtype=np.float32)
    c = C.astype(np.float32)[None, :, None]
    x = np.broadcast_to(xs, (S, N, xmax + 1)).copy()
    fp = np.zeros_like(x)
    fr = np.zeros_like(x)
    for t in range(T):
        x += step[:, :, t:t + 1]
        fp += np.maximum(-x, 0)
        fr += np.maximum(x - c, 0)
        np.clip(x, 0, c, out=x)
    over = xs[None, None, :] > c
    fp[np.broadcast_to(over, fp.shape)] = np.inf
    fr[np.broadcast_to(over, fr.shape)] = np.inf
    return fp, fr


if __name__ == "__main__":
    import sys
    if "--day" in sys.argv:
        z = build(config.DAY)
        np.savez_compressed(PATH_DAY, **z)
        print(f"{len(z['dates'])} full-day scenarios, {z['P'].shape} -> {PATH_DAY}")
        sys.exit()
    z = build()
    np.savez_compressed(PATH, **z)
    P, R = z["P"], z["R"]
    print(f"{len(z['dates'])} scenarios ({z['dates'][0]} -> {z['dates'][-1]}), {len(z['ids'])} stations -> {PATH}")
    print(f"per morning: pickups mean {P.sum(axis=(1, 2)).mean():.0f}, returns mean {R.sum(axis=(1, 2)).mean():.0f}")
    # check against morning_flows (corrected if CENSORING): totals per day should match
    name = "morning_flows_corrected.parquet" if config.CENSORING else "morning_flows.parquet"
    m = pd.read_parquet(config.OUT / name)
    m = m[m.station_id.isin(z["ids"])]
    m["date"] = pd.to_datetime(m.date).dt.date
    tot = m.groupby("date").pickups.sum()
    ours = pd.Series(P.sum(axis=(1, 2)), index=z["dates"].astype(object))
    j = pd.concat([tot, ours], axis=1, keys=["morning_flows", "scenarios"]).dropna()
    print(f"check vs {name}: max relative gap in daily pickups {((j.scenarios / j.morning_flows - 1).abs()).max():.3%}")
    # convexity check of the cost curves on a few scenarios
    C = np.full(len(z["ids"]), 25)
    fp, fr = cost_curves((R - P)[:5], C, 25)
    cost = 3 * fp + fr
    d2 = np.diff(cost, 2, axis=2)
    print(f"cost curves convex (min 2nd difference): {d2.min():.4f}")
