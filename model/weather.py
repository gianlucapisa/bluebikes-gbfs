"""Weather forecasts for the forecast regression (PLAN.md 4.3, D19).

Open-Meteo, one point in central Boston, hourly precipitation and temperature_2m, local time.
    - Days up to today: Historical Forecast API (archived recent model runs, ~0-24 h ahead).
    - Days after today: the normal Forecast API (re-run the script later to replace them).
Per day: rain = 1 if 06-10 precipitation >= 1 mm; temp = mean 06-10 temperature (deg C).
Saved to data/weather/forecast_daily.csv (committed, so everyone uses the same file).

Usage (from the repo root):  python -m model.weather
"""
import json
import os
import ssl
import urllib.parse
import urllib.request
from datetime import date, timedelta

import pandas as pd

from model import config

LAT, LON = 42.36, -71.06
START, END = date(2025, 11, 1), date(2026, 12, 3)
RAIN_MM = 1.0
HISTORICAL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
FORECAST = "https://api.open-meteo.com/v1/forecast"
PATH = config.DATA / "weather" / "forecast_daily.csv"
# python.org builds on macOS ship without CA certificates; fall back to the system bundle there
_SSL = ssl.create_default_context(cafile="/etc/ssl/cert.pem") if os.path.exists("/etc/ssl/cert.pem") else None


def _hourly(url: str, start: date, end: date) -> pd.DataFrame:
    q = {"latitude": LAT, "longitude": LON, "hourly": "precipitation,temperature_2m",
         "timezone": config.TZ, "start_date": start.isoformat(), "end_date": end.isoformat()}
    with urllib.request.urlopen(f"{url}?{urllib.parse.urlencode(q)}", timeout=60, context=_SSL) as r:
        h = json.load(r)["hourly"]
    return pd.DataFrame({"time": pd.to_datetime(h["time"]), "precip_mm": h["precipitation"],
                         "temp_c": h["temperature_2m"]})


def daily(hourly: pd.DataFrame) -> pd.DataFrame:
    """rain / temp per day from the hours in the morning window [06, 10)."""
    h = hourly[hourly.time.dt.hour.between(config.MORNING[0], config.MORNING[1] - 1)].dropna()
    d = h.groupby(h.time.dt.date).agg(precip_mm=("precip_mm", "sum"), temp=("temp_c", "mean"),
                                      hours=("temp_c", "size"))
    d = d[d.hours == config.MORNING[1] - config.MORNING[0]].drop(columns="hours")
    d["rain"] = (d.precip_mm >= RAIN_MM).astype(int)
    return d.rename_axis("date").reset_index().round({"precip_mm": 2, "temp": 2})


def fetch(today: date | None = None) -> pd.DataFrame:
    today = today or date.today()
    parts = [daily(_hourly(HISTORICAL, START, min(END, today))).assign(source="historical_forecast")]
    if END > today:
        parts.append(daily(_hourly(FORECAST, today + timedelta(days=1), END)).assign(source="forecast"))
    return pd.concat(parts, ignore_index=True)[["date", "rain", "temp", "precip_mm", "source"]]


def load() -> pd.DataFrame:
    w = pd.read_csv(PATH, parse_dates=["date"])
    w["date"] = w.date.dt.date
    return w.set_index("date")


if __name__ == "__main__":
    w = fetch()
    PATH.parent.mkdir(parents=True, exist_ok=True)
    w.to_csv(PATH, index=False)
    print(f"{len(w)} days, {w.date.min()} -> {w.date.max()} -> {PATH}")
    print(w.source.value_counts().to_string())
    print(f"rain mornings: {w.rain.sum()} ({w.rain.mean():.0%}); temp {w.temp.min():.1f} .. {w.temp.max():.1f} C")
    missing = sorted(set(pd.date_range(START, END).date) - set(w.date))
    print(f"missing days: {missing[:10]}{' ...' if len(missing) > 10 else ''}")
