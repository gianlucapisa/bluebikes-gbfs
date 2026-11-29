"""Forecast of each station's 06-10 net outflow (PLAN.md 4.2).

Phase 1 (this file so far): the stand-in / baseline forecast.
    f_i = mean, s_i = std of weekday 06-10 net outflow (pickups - returns) over the last
    BASELINE_WEEKS weeks of trips before the morning, model days only (no weekends, no holidays).
Trips end Oct 31, 2026, so every November morning uses Sep 6 - Oct 31 (same window as the
typical rates in log_flows.py). Stations with no trip history get f = s = 0.

Phase 2 adds the OLS per station here; it must beat this baseline on October.
"""
from datetime import date, timedelta

import pandas as pd

from model import config
from model.calendar import is_model_day


def baseline(before: date) -> pd.DataFrame:
    """f, s per station_id from the BASELINE_WEEKS weeks of model days before `before`."""
    m = pd.read_parquet(config.OUT / "morning_flows.parquet", columns=["station_id", "date", "net_outflow"])
    m["date"] = pd.to_datetime(m["date"]).dt.date
    last = min(before - timedelta(days=1), m.date.max())
    first = last - timedelta(weeks=config.BASELINE_WEEKS) + timedelta(days=1)
    m = m[(m.date >= first) & (m.date <= last)]
    m = m[m.date.map(is_model_day)]
    fc = m.groupby("station_id").net_outflow.agg(f="mean", s="std").fillna(0.0)
    fc.attrs["window"] = (m.date.min(), m.date.max(), m.date.nunique())
    return fc
