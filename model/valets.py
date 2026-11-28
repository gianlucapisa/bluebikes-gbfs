"""Valet stations to exclude everywhere (PLAN.md D18, Section 7.3).

Rule: on October 2026 model days (weekdays, no holidays), a station is a valet station if its
median 06-10 net inflow (returns - pickups) is larger than its capacity. Staff stack extra bikes
in a corral there, so the GBFS feed can't be trusted.

Usage (from the repo root):  python -m model.valets     # writes out/valets.csv
"""
from datetime import date

import pandas as pd

from model import config
from model.calendar import is_model_day

OCTOBER = (date(2026, 10, 1), date(2026, 10, 31))
EXPECTED = {"Ames St at Main St", "Longwood Ave at Binney St"}   # Bluebikes' official valet list
PATH = config.OUT / "valets.csv"


def find_valets() -> pd.DataFrame:
    """All active stations ranked by median net inflow / capacity, with an is_valet flag."""
    st = pd.read_parquet(config.OUT / "stations.parquet")
    st = st[st.active]
    mf = pd.read_parquet(config.OUT / "morning_flows.parquet")
    mf["date"] = pd.to_datetime(mf["date"]).dt.date
    oct_ = mf[mf.date.between(*OCTOBER) & mf.date.map(is_model_day)]
    inflow = (-oct_.net_outflow).groupby(oct_.short_name).agg(median_inflow="median", max_inflow="max")
    t = st[["short_name", "station_id", "name", "capacity"]].merge(inflow, on="short_name")
    t["ratio"] = t.median_inflow / t.capacity
    t["is_valet"] = t.median_inflow > t.capacity
    return t.sort_values("ratio", ascending=False).reset_index(drop=True)


def load_valet_ids() -> set[str]:
    """GBFS station_ids of valet stations (reads out/valets.csv)."""
    return set(pd.read_csv(PATH, dtype=str).station_id)


if __name__ == "__main__":
    t = find_valets()
    valets = t[t.is_valet]
    valets[["short_name", "station_id", "name", "capacity", "median_inflow", "max_inflow"]].to_csv(PATH, index=False)
    print(t.head(5)[["name", "capacity", "median_inflow", "max_inflow", "ratio"]].to_string(index=False))
    found = set(valets.name)
    assert found == EXPECTED, f"valet rule changed: got {sorted(found)}"
    print(f"\nOK: {len(valets)} valet stations saved to {PATH}")
