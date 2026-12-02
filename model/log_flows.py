"""Cleaned 5-minute morning flows from our GBFS logs (PLAN.md 4.1 step 3, 5.4, D17, D23).

For each morning and station (active, not valet) we read num_bikes_available at 06:00, 06:05, ...,
10:00 (49 snapshots -> 48 steps). Then:

1. Van moves (D17): a step with |change| >= VAN_MOVE_THRESHOLD is set to 0 and counted.
2. Hidden demand (D23): if the REAL station was empty at the start of a step (0 bikes), riders who
   gave up left no trace, so we add the typical pickups for that station and hour:
       extra_pickups = mean model-day pickups in that hour / 12
   Same with returns when the real station was full (0 free docks). Typical rates come from the
   last BASELINE_WEEKS weeks of trips (model days only), like the stand-in forecast.

The replay (evaluate.py) applies, per step:  x <- x + delta - extra_pickups + extra_returns.
Missing snapshots are filled forward, so a change across a gap lands on the next logged step.

Usage (from the repo root):
    python -m model.log_flows        # all tuning + test days that are logged
Writes out/log_flows.parquet (one row per station x morning x step) and
       out/log_flows_summary.csv (per morning: van moves removed, hidden demand added).
"""
from datetime import date, datetime, timedelta

import pandas as pd

from model import config
from model.calendar import is_model_day
from model.valets import load_valet_ids

STEPS = (config.MORNING[1] - config.MORNING[0]) * 60 // config.STEP_MIN   # 48
COLS = ["station_id", "num_bikes_available", "num_docks_available", "is_installed"]


def station_list() -> pd.DataFrame:
    """Active stations minus valets (PLAN.md 4.1 step 1)."""
    st = pd.read_parquet(config.OUT / "stations.parquet")
    st = st[st.active & st.in_gbfs & ~st.station_id.isin(load_valet_ids())]
    return st[["station_id", "short_name"]].reset_index(drop=True)


def n_steps(window=config.MORNING) -> int:
    return (window[1] - window[0]) * 60 // config.STEP_MIN


def _grid(d: date, window=config.MORNING) -> pd.DatetimeIndex:
    """The local snapshot times of the window (06:00 ... 10:00 by default: 49) on day d."""
    start = pd.Timestamp(datetime(d.year, d.month, d.day, window[0])).tz_localize(config.TZ)
    return pd.date_range(start, periods=n_steps(window) + 1, freq=f"{config.STEP_MIN}min")


def read_morning(d: date, stations: pd.DataFrame, window=config.MORNING) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """Bikes and free docks per station (rows) x snapshot (49 columns), plus # missing snapshots."""
    grid = _grid(d, window)
    STEPS = n_steps(window)
    bikes, docks, missing = {}, {}, 0
    for k, t in enumerate(grid):
        u = t.tz_convert("UTC")
        path = config.DATA / "status" / f"{u:%Y-%m-%d}" / f"{u:%H%M%S}.csv.gz"
        if not path.exists():
            missing += 1
            continue
        s = pd.read_csv(path, usecols=COLS, dtype={"station_id": str})
        s = s[s.is_installed == 1].set_index("station_id")
        bikes[k], docks[k] = s.num_bikes_available, s.num_docks_available
    ids = stations.station_id
    b = pd.DataFrame(bikes).reindex(index=ids, columns=range(STEPS + 1)).ffill(axis=1).bfill(axis=1)
    o = pd.DataFrame(docks).reindex(index=ids, columns=range(STEPS + 1)).ffill(axis=1).bfill(axis=1)
    return b, o, missing


def typical_rates(before: date, window=config.MORNING) -> pd.DataFrame:
    """Mean pickups/returns per station x hour (in the window) over the last BASELINE_WEEKS of model days."""
    h = pd.read_parquet(config.OUT / "hourly_flows.parquet")
    h["date"] = pd.to_datetime(h["date"]).dt.date
    last = min(before - timedelta(days=1), h.date.max())
    first = last - timedelta(weeks=config.BASELINE_WEEKS) + timedelta(days=1)
    days = [first + timedelta(i) for i in range((last - first).days + 1)]
    days = [d for d in days if is_model_day(d)]
    m = h[h.date.isin(days) & h.hour.between(window[0], window[1] - 1)]
    r = m.groupby(["station_id", "hour"])[["pickups", "returns"]].sum() / len(days)
    if config.CENSORING:                                  # riders who found the station empty/full (4.4)
        from model.censoring import factors
        f = factors(window).set_index(["station_id", "hour"])
        r["pickups"] *= f.pick_factor.reindex(r.index).fillna(1.0)
        r["returns"] *= f.ret_factor.reindex(r.index).fillna(1.0)
    return r.rename(columns={"pickups": "pick_rate", "returns": "ret_rate"}).reset_index()


def morning_flows(d: date, stations: pd.DataFrame, rates: pd.DataFrame,
                  window=config.MORNING) -> tuple[pd.DataFrame, dict]:
    STEPS = n_steps(window)
    b, o, missing = read_morning(d, stations, window)
    if missing == STEPS + 1:
        raise FileNotFoundError(f"no snapshots for {d} {window}")
    no_data = b.isna().all(axis=1)                       # station never reported this morning
    b, o = b[~no_data], o[~no_data]
    raw = b.diff(axis=1).iloc[:, 1:].to_numpy()           # 48 steps
    van = abs(raw) >= config.VAN_MOVE_THRESHOLD
    times = _grid(d, window)[:-1]
    out = pd.DataFrame({
        "date": d,
        "station_id": b.index.repeat(STEPS),
        "step": list(range(STEPS)) * len(b),
        "time": list(times.strftime("%H:%M")) * len(b),
        "hour": list(times.hour) * len(b),
        "bikes_start": b.iloc[:, :-1].to_numpy().ravel().astype(int),
        "docks_start": o.iloc[:, :-1].to_numpy().ravel().astype(int),
        "delta_raw": raw.ravel().astype(int),
        "van_move": van.ravel(),
    })
    out["delta"] = out.delta_raw.where(~out.van_move, 0)
    out = out.merge(rates, on=["station_id", "hour"], how="left").fillna({"pick_rate": 0.0, "ret_rate": 0.0})
    per_step = 60 / config.STEP_MIN
    out["extra_pickups"] = (out.bikes_start == 0) * out.pick_rate / per_step
    out["extra_returns"] = (out.docks_start == 0) * out.ret_rate / per_step
    out = out.drop(columns=["pick_rate", "ret_rate"])
    summary = {
        "date": d, "stations": len(b), "stations_no_data": int(no_data.sum()), "missing_snapshots": missing,
        "van_steps_removed": int(out.van_move.sum()),
        "van_bikes_removed": int(out.delta_raw[out.van_move].abs().sum()),
        "empty_steps": int((out.bikes_start == 0).sum()), "full_steps": int((out.docks_start == 0).sum()),
        "extra_pickups": round(out.extra_pickups.sum(), 1), "extra_returns": round(out.extra_returns.sum(), 1),
    }
    return out, summary


def build(days: list[date], window=config.MORNING) -> tuple[pd.DataFrame, pd.DataFrame]:
    stations = station_list()
    rates = typical_rates(min(days), window)
    parts, rows = [], []
    for d in days:
        try:
            f, s = morning_flows(d, stations, rates, window)
        except FileNotFoundError as e:
            print(f"skip: {e}")
            continue
        parts.append(f)
        rows.append(s)
    return pd.concat(parts, ignore_index=True), pd.DataFrame(rows)


def load(day: bool = False) -> pd.DataFrame:
    """06-10 flows, or the full-day 06-24 flows (day=True, for the two-stage model)."""
    return pd.read_parquet(config.OUT / ("log_flows_day.parquet" if day else "log_flows.parquet"))


if __name__ == "__main__":
    import sys
    day = "--day" in sys.argv                       # full day 06-24 for the two-stage model
    window = config.DAY if day else config.MORNING
    tag = "_day" if day else ""
    flows, summary = build(sorted(config.TUNING_DAYS + config.TEST_DAYS), window)
    flows.to_parquet(config.OUT / f"log_flows{tag}.parquet", index=False)
    summary.to_csv(config.OUT / f"log_flows{tag}_summary.csv", index=False)
    print(summary.to_string(index=False))
    print(f"\n{len(flows):,} rows -> out/log_flows{tag}.parquet")
