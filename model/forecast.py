"""Forecast of each station's 06-10 net outflow (PLAN.md 4.2, D10, D11).

Baseline (stand-in): f_i = mean, s_i = std of weekday 06-10 net outflow over the last BASELINE_WEEKS
weeks of trips before the morning, model days only. Trips end Oct 31, 2026, so every November morning
uses Sep 6 - Oct 31 (same window as the typical rates in log_flows.py).

Hybrid OLS per station (D10, changed 11-29): the 8-week baseline sets the level, the OLS adds the
effects of weather, weekday and school as differences from it:
    net_outflow - anchor = b0 + b1 rain + b2 (temp - temp_anchor) + b3 tue + ... + b6 fri
                           + b7 (school - school_anchor) + e
anchor = the baseline mean over the 8 weeks of model days before the 1st of the morning's month
(for November: Sep 6 - Oct 31, the same as the baseline); temp_anchor / school_anchor = mean temperature
and school share over that same window. Why: a plain OLS fitted on a whole year misses each station's
current level and was worse than the baseline on October (MAE +5%, RMSE +13%).
Training starts Jan 2026 (the first month with a full 8-week history). Weather = Open-Meteo forecasts
(model/weather.py), school flag from model/calendar.py, holidays removed. A station's training mornings
start at its first trip. Small stations (< MIN_MORNINGS training mornings, or median pickups + returns
< MIN_ACTIVITY) use the anchor alone (= the baseline).

Steps (4.2): fit on Jan -> Sep 2026, predict October -> MAE/RMSE vs the baseline and s_i = std of each
station's October errors (D11); refit on Jan -> Oct 2026 for November.

Usage (from the repo root):
    python -m model.forecast      # October validation + coefficients -> results/
"""
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd

from model import config
from model.calendar import is_model_day, school_flag

FEATURES = ["const", "rain", "temp_d", "tue", "wed", "thu", "fri", "school_d"]
MIN_MORNINGS = 60
MIN_ACTIVITY = 2
TRAIN = (date(2026, 1, 1), date(2026, 9, 30))
VALID = (date(2026, 10, 1), date(2026, 10, 31))
FINAL = (date(2026, 1, 1), date(2026, 10, 31))


def _morning_flows() -> pd.DataFrame:
    """06-10 flows per station x day; censoring-corrected (model/censoring.py) when config.CENSORING."""
    name = "morning_flows_corrected.parquet" if config.CENSORING else "morning_flows.parquet"
    m = pd.read_parquet(config.OUT / name, columns=["station_id", "date", "pickups", "returns", "net_outflow"])
    m["date"] = pd.to_datetime(m["date"]).dt.date
    return m


def baseline(before: date, m: pd.DataFrame | None = None) -> pd.DataFrame:
    """f, s per station_id from the BASELINE_WEEKS weeks of model days before `before`."""
    m = _morning_flows() if m is None else m
    last = min(before - timedelta(days=1), m.date.max())
    first = last - timedelta(weeks=config.BASELINE_WEEKS) + timedelta(days=1)
    m = m[(m.date >= first) & (m.date <= last)]
    m = m[m.date.map(is_model_day)]
    fc = m.groupby("station_id").net_outflow.agg(f="mean", s="std").fillna(0.0)
    fc.attrs["window"] = (m.date.min(), m.date.max(), m.date.nunique())
    return fc


def weather_days(days) -> pd.DataFrame:
    """rain, temp, school, weekday dummies per date."""
    from model.weather import load as load_weather
    w = load_weather()
    days = pd.Index(sorted(set(days)), name="date")
    missing = [d for d in days if d not in w.index]
    assert not missing, f"no weather for {missing[:5]}: run python -m model.weather"
    X = pd.DataFrame(index=days)
    X["rain"] = w.rain.reindex(days).to_numpy(float)
    X["temp"] = w.temp.reindex(days).to_numpy(float)
    dow = np.array([d.weekday() for d in days])
    for i, name in enumerate(["tue", "wed", "thu", "fri"], start=1):
        X[name] = (dow == i).astype(float)
    X["school"] = [float(school_flag(d)) for d in days]
    return X


def _month(d: date) -> date:
    return date(d.year, d.month, 1)


@lru_cache(maxsize=64)
def _anchor(month: date) -> tuple[pd.DataFrame, float, float]:
    """Anchor for mornings in `month`: baseline per station, mean temp and school share of its window."""
    base = baseline(month, _morning_flows())
    w0, w1, _ = base.attrs["window"]
    days = [d for d in pd.date_range(w0, w1).date if is_model_day(d)]
    W = weather_days(days)
    return base, float(W.temp.mean()), float(W.school.mean())


def rows(days, stations=None, m: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per station x morning: anchor, FEATURES and (if m is given) the observed net outflow."""
    days = sorted(d for d in set(days) if is_model_day(d))
    W = weather_days(days)
    parts = []
    for month in sorted({_month(d) for d in days}):
        base, temp_a, school_a = _anchor(month)
        ds = [d for d in days if _month(d) == month]
        ids = base.index if stations is None else pd.Index(stations)
        g = pd.DataFrame({"station_id": np.repeat(ids, len(ds)), "date": np.tile(ds, len(ids))})
        g["anchor"] = g.station_id.map(base.f).fillna(0.0).to_numpy()
        g["s_base"] = g.station_id.map(base.s).fillna(0.0).to_numpy()
        Wd = W.loc[g.date]
        g["const"] = 1.0
        g["rain"] = Wd.rain.to_numpy()
        g["temp_d"] = Wd.temp.to_numpy() - temp_a
        for c in ["tue", "wed", "thu", "fri"]:
            g[c] = Wd[c].to_numpy()
        g["school_d"] = Wd.school.to_numpy() - school_a
        parts.append(g)
    r = pd.concat(parts, ignore_index=True)
    if m is not None:
        r = r.merge(m, on=["station_id", "date"], how="inner")
        first = m[(m.pickups + m.returns) > 0].groupby("station_id").date.min()
        r = r[r.date >= r.station_id.map(first)]          # station not open yet (zero-filled trips)
    return r


def fit(train: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """OLS per station of (net_outflow - anchor) on FEATURES. Returns coefficients, standard errors
    (station x FEATURES), and whether each station is large enough to use them."""
    coef, se, use = {}, {}, {}
    for sid, g in train.groupby("station_id"):
        X = g[FEATURES].to_numpy(float)
        y = (g.net_outflow - g.anchor).to_numpy(float)
        use[sid] = len(g) >= MIN_MORNINGS and (g.pickups + g.returns).median() >= MIN_ACTIVITY
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        sigma2 = np.sum((y - X @ beta) ** 2) / max(len(y) - len(FEATURES), 1)
        coef[sid] = beta
        se[sid] = np.sqrt(np.clip(np.diag(sigma2 * np.linalg.pinv(X.T @ X)), 0, None))
    coef = pd.DataFrame.from_dict(coef, orient="index", columns=FEATURES)
    se = pd.DataFrame.from_dict(se, orient="index", columns=FEATURES)
    return coef, se, pd.Series(use, name="use_ols")


def predict(r: pd.DataFrame, coef: pd.DataFrame, use: pd.Series) -> pd.DataFrame:
    """Adds f (anchor + OLS adjustment, or the anchor alone for small stations) and model to rows r."""
    r = r.copy()
    ols = r.station_id.map(use).fillna(False).astype(bool).to_numpy()
    B = coef.reindex(r.station_id).fillna(0.0).to_numpy()
    adj = np.einsum("ij,ij->i", r[FEATURES].to_numpy(float), B)
    r["f"] = r.anchor + np.where(ols, adj, 0.0)
    r["model"] = np.where(ols, "ols", "baseline")
    return r


def validate(m: pd.DataFrame | None = None) -> dict:
    """PLAN.md 4.2 steps 1-3: fit on TRAIN, predict October, errors vs the 8-week baseline (= the anchor,
    the 8 weeks before Oct 1: same information). s_i (D11) = std of each station's October errors."""
    m = _morning_flows() if m is None else m
    tr = rows(pd.date_range(*TRAIN).date, m=m)
    coef, se, use = fit(tr)
    v = predict(rows(pd.date_range(*VALID).date, m=m), coef, use)
    v["err_model"] = v.net_outflow - v.f
    v["err_base"] = v.net_outflow - v.anchor
    s = v.groupby("station_id").err_model.std().fillna(0.0).rename("s")
    return {"rows": v, "s": s, "coef": coef, "se": se, "use": use}


def error_table(v: pd.DataFrame) -> pd.DataFrame:
    out = []
    for subset, g in [("all stations", v), ("OLS stations", v[v.model == "ols"]),
                      ("fallback stations", v[v.model == "baseline"])]:
        for name, col in [("8-week baseline", "err_base"), ("hybrid OLS (+ fallback)", "err_model")]:
            e = g[col]
            out.append({"stations": subset, "model": name, "n_station_days": len(e),
                        "MAE": e.abs().mean(), "RMSE": np.sqrt((e ** 2).mean()), "bias": e.mean()})
    t = pd.DataFrame(out)
    b = t[t.model == "8-week baseline"].set_index("stations")
    t["MAE_vs_baseline"] = t.MAE / t.stations.map(b.MAE) - 1
    t["RMSE_vs_baseline"] = t.RMSE / t.stations.map(b.RMSE) - 1
    return t.round(4)


@lru_cache(maxsize=1)
def _final():
    m = _morning_flows()
    val = validate(m)
    coef, se, use = fit(rows(pd.date_range(*FINAL).date, m=m))
    return coef, se, use, val["s"]


def ols(d: date) -> pd.DataFrame:
    """f, s per station_id for morning d (same shape as baseline): hybrid OLS fitted on Jan -> Oct 2026,
    the anchor alone for small stations; s_i from the October validation errors (D11)."""
    coef, _, use, s = _final()
    p = predict(rows([d]), coef, use).set_index("station_id")
    fc = pd.DataFrame({"f": p.f, "s": s.reindex(p.index).fillna(p.s_base), "model": p.model})
    fc.attrs["window"] = (FINAL[0], FINAL[1], "hybrid ols")
    return fc


if __name__ == "__main__":
    val = validate()
    t = error_table(val["rows"])
    config.RESULTS.mkdir(exist_ok=True)
    t.to_csv(config.RESULTS / "forecast_validation.csv", index=False)
    print("October 2026 validation (fit Jan -> Sep 2026):")
    print(t.to_string(index=False))
    n_ols = int(val["use"].sum())
    print(f"\nstations: {n_ols} OLS, {len(val['use']) - n_ols} fallback")

    coef, se, use, s = _final()
    st = pd.read_parquet(config.OUT / "stations.parquet").set_index("station_id")
    out = coef.add_prefix("b_").join(se.add_prefix("se_")).join(use).join(s)
    out.insert(0, "name", st.name.reindex(out.index))
    out.rename_axis("station_id").reset_index().round(4).to_csv(config.RESULTS / "forecast_coefficients.csv", index=False)
    from model.valets import load_valet_ids
    big = out[out.use_ols & ~out.index.isin(load_valet_ids())]
    print(f"\nfinal fit (Jan -> Oct 2026), {len(big)} OLS stations (valets left out); "
          f"share of stations with |t| > 2 / median coefficient:")
    print(pd.DataFrame({c: {"share |t|>2": ((big[f"b_{c}"] / big[f"se_{c}"]).abs() > 2).mean(),
                            "median": big[f"b_{c}"].median()} for c in FEATURES}).T.round(3).to_string())
    for col in ["rain", "temp_d", "school_d"]:
        ex = big.reindex(big[f"b_{col}"].abs().sort_values(ascending=False).index).head(3)
        print(f"\nlargest {col} effects:")
        print(ex[["name", f"b_{col}", f"se_{col}"]].round(2).to_string(index=False))
