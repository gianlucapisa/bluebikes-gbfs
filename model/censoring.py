"""Censoring correction: add back the riders the trip data never sees (PLAN.md 4.4, D9).

When a station is empty, would-be riders leave without a trip; when it is full, riders return elsewhere.
From the November logs (merge.py -> out/tau_station_dow_hour.csv) we take, per station x hour, the share
of time the station was empty / full on weekdays (Mon-Fri averaged, less noisy than one weekday), and
scale the historical trips at that station and hour:
    corrected pickups = pickups / max(1 - share_empty, 1 / CENSORING_CAP)
    corrected returns = returns / max(1 - share_full,  1 / CENSORING_CAP)
The cap means demand grows at most x3. Valet stations keep factor 1 (staff take overflow, D18).
Assumption to state: a station that tends to run empty in November behaved the same way in earlier months.

Output: out/morning_flows_corrected.parquet (same columns as morning_flows, values corrected) and
the factors per station x hour. With config.CENSORING = True, forecast.py reads the corrected file and
log_flows.py uses corrected typical rates for the hidden demand in the replay.

Usage (from the repo root):  python merge.py && python -m model.censoring
"""
import numpy as np
import pandas as pd

from model import config

PATH = config.OUT / "morning_flows_corrected.parquet"


def factors(window=config.MORNING) -> pd.DataFrame:
    """pick_factor, ret_factor per station_id x hour in the window (06-09 by default)."""
    from model.valets import load_valet_ids
    tau = pd.read_csv(config.OUT / "tau_station_dow_hour.csv", dtype={"station_id": str})
    tau = tau[(tau.dow < 5) & tau.hour.between(window[0], window[1] - 1)]
    t = tau.groupby(["station_id", "hour"])[["share_empty", "share_full"]].mean().reset_index()
    floor = 1 / config.CENSORING_CAP
    t["pick_factor"] = 1 / np.maximum(1 - t.share_empty, floor)
    t["ret_factor"] = 1 / np.maximum(1 - t.share_full, floor)
    valet = t.station_id.isin(load_valet_ids())
    t.loc[valet, ["pick_factor", "ret_factor"]] = 1.0
    return t


def corrected_morning_flows(f: pd.DataFrame) -> pd.DataFrame:
    """morning_flows with 06-10 pickups/returns rebuilt from the corrected hourly flows."""
    h = pd.read_parquet(config.OUT / "hourly_flows.parquet")
    h = h[h.hour.between(config.MORNING[0], config.MORNING[1] - 1)]
    h = h.merge(f[["station_id", "hour", "pick_factor", "ret_factor"]], on=["station_id", "hour"], how="left")
    h["pickups"] = h.pickups * h.pick_factor.fillna(1.0)
    h["returns"] = h.returns * h.ret_factor.fillna(1.0)
    h["date"] = pd.to_datetime(h.date).dt.date
    c = h.groupby(["station_id", "date"])[["pickups", "returns"]].sum()
    m = pd.read_parquet(config.OUT / "morning_flows.parquet")
    m["date"] = pd.to_datetime(m.date).dt.date
    key = pd.MultiIndex.from_frame(m[["station_id", "date"]])
    m["pickups"] = c.pickups.reindex(key).fillna(0.0).to_numpy()
    m["returns"] = c.returns.reindex(key).fillna(0.0).to_numpy()
    m["net_outflow"] = m.pickups - m.returns
    return m


if __name__ == "__main__":
    from model.calendar import is_model_day
    f = factors()
    f.to_csv(config.OUT / "censoring_factors.csv", index=False)
    c = corrected_morning_flows(f)
    c.to_parquet(PATH, index=False)
    raw = pd.read_parquet(config.OUT / "morning_flows.parquet")
    raw["date"] = pd.to_datetime(raw.date).dt.date
    sel = lambda m: m[m.date.map(is_model_day)]
    r, k = sel(raw), sel(c)
    print(f"factors: {len(f)} station-hours; pickups x>1.1 at {(f.pick_factor > 1.1).mean():.0%}, "
          f"capped (x3) at {(f.pick_factor >= config.CENSORING_CAP - 1e-9).sum()}; "
          f"returns x>1.1 at {(f.ret_factor > 1.1).mean():.0%}, capped at {(f.ret_factor >= config.CENSORING_CAP - 1e-9).sum()}")
    tot = pd.DataFrame({"raw": r[["pickups", "returns"]].sum(), "corrected": k[["pickups", "returns"]].sum()})
    tot["uplift"] = tot.corrected / tot.raw - 1
    # busiest = top 20 stations by raw 06-10 pickups + returns
    busy = r.groupby("station_id")[["pickups", "returns"]].sum().sum(axis=1).nlargest(20).index
    b = pd.DataFrame({"raw": r[r.station_id.isin(busy)][["pickups", "returns"]].sum(),
                      "corrected": k[k.station_id.isin(busy)][["pickups", "returns"]].sum()})
    b["uplift"] = b.corrected / b.raw - 1
    # stations hit hardest
    per = pd.DataFrame({"raw": r.groupby("station_id").pickups.sum(), "corr": k.groupby("station_id").pickups.sum()})
    per = per[per.raw >= 500]
    per["uplift"] = per["corr"] / per.raw - 1
    st = pd.read_parquet(config.OUT / "stations.parquet").set_index("station_id")
    top = per.nlargest(5, "uplift").join(st.name)
    out = pd.concat({"all stations": tot, "top-20 busiest": b}).round(3)
    config.RESULTS.mkdir(exist_ok=True)
    out.to_csv(config.RESULTS / "censoring_uplift.csv")
    print("\n06-10 weekday demand, Nov 2025 -> Oct 2026, before vs after the correction:")
    print(out.to_string())
    print("\nlargest pickup uplift (stations with >= 500 morning pickups in the year):")
    print(top[["name", "raw", "corr", "uplift"]].round(2).to_string(index=False))
    print(f"\n-> {PATH}")
