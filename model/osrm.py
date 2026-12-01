"""Real road distances between active stations from OSRM (PLAN.md D20, Section 9 upgrade 4).

Downloads the car road distance (km) and free-flow duration for every ordered pair of active stations
from the public OSRM demo server (table service, blocks of BLOCK x BLOCK stations, ~1 request/s) and
saves data/distances_osrm.parquet (committed, so nobody has to download it again).

The routing keeps the van speed of D6 (VAN_KMH on road distance): minutes = osrm_km / VAN_KMH x 60.
Only the geometry changes (bridges over the Charles, one-way streets), not the speed assumption.
OSRM's own free-flow minutes are kept in the file for reference.

config.DISTANCES picks the matrix routing uses: "osrm" (this file) or "straight" (straight x 1.3).

Usage (from the repo root):  python -m model.osrm          # download (~3 min) + compare
"""
import json
import os
import ssl
import time
import urllib.request

import numpy as np
import pandas as pd

from model import config

PATH = config.DATA / "distances_osrm.parquet"
SERVER = "https://router.project-osrm.org/table/v1/driving/"
BLOCK = 50
_SSL = ssl.create_default_context(cafile="/etc/ssl/cert.pem") if os.path.exists("/etc/ssl/cert.pem") else None


def _table(src: pd.DataFrame, dst: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    pts = pd.concat([src, dst])
    coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in zip(pts.lat, pts.lon))
    s = ";".join(str(i) for i in range(len(src)))
    d = ";".join(str(len(src) + i) for i in range(len(dst)))
    url = f"{SERVER}{coords}?sources={s}&destinations={d}&annotations=distance,duration"
    req = urllib.request.Request(url, headers={"User-Agent": "bike-rebalancing-class-project"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60, context=_SSL) as r:
                j = json.load(r)
            if j.get("code") == "Ok":
                return np.array(j["distances"], float) / 1000, np.array(j["durations"], float) / 60
            raise RuntimeError(j.get("code"))
        except Exception as e:                      # rate limit or a hiccup: wait and retry
            if attempt == 4:
                raise
            time.sleep(5 * (attempt + 1))


def download() -> pd.DataFrame:
    st = pd.read_parquet(config.OUT / "stations.parquet")
    st = st[st.active].reset_index(drop=True)
    n = len(st)
    km = np.full((n, n), np.nan)
    mins = np.full((n, n), np.nan)
    blocks = range(0, n, BLOCK)
    total, done = len(blocks) ** 2, 0
    for i in blocks:
        for j in blocks:
            a, b = st.iloc[i:i + BLOCK], st.iloc[j:j + BLOCK]
            km[i:i + BLOCK, j:j + BLOCK], mins[i:i + BLOCK, j:j + BLOCK] = _table(a[["lat", "lon"]], b[["lat", "lon"]])
            done += 1
            if done % 20 == 0:
                print(f"  {done}/{total} blocks", flush=True)
            time.sleep(1)
    ids = st.station_id.to_numpy()
    I, J = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    keep = I.ravel() != J.ravel()
    return pd.DataFrame({"from_id": ids[I.ravel()][keep], "to_id": ids[J.ravel()][keep],
                         "km_osrm": km.ravel()[keep], "minutes_osrm_freeflow": mins.ravel()[keep]})


def distances() -> pd.DataFrame:
    """from_id, to_id, minutes for routing, per config.DISTANCES."""
    d = pd.read_parquet(config.OUT / "distances.parquet", columns=["from_id", "to_id", "minutes"])
    if config.DISTANCES == "straight":
        return d
    o = pd.read_parquet(PATH)
    o["minutes"] = o.km_osrm / config.VAN_KMH * 60
    o = d[["from_id", "to_id"]].merge(o[["from_id", "to_id", "minutes"]], on=["from_id", "to_id"], how="left")
    missing = o.minutes.isna()
    if missing.any():                               # station added after the download: straight-line fallback
        o.loc[missing, "minutes"] = d.minutes[missing.to_numpy()].to_numpy()
    return o


if __name__ == "__main__":
    if not PATH.exists():
        o = download()
        o.to_parquet(PATH, index=False)
        print(f"-> {PATH}: {len(o):,} pairs")
    o = pd.read_parquet(PATH)
    d = pd.read_parquet(config.OUT / "distances.parquet")
    j = d.merge(o, on=["from_id", "to_id"])
    r = j.km_osrm / j.km_straight
    print(f"pairs matched: {len(j):,} of {len(d):,}; OSRM km missing: {j.km_osrm.isna().sum()}")
    print(f"OSRM road km / straight km: median {r.median():.2f}, mean {r.mean():.2f}, "
          f"p90 {r.quantile(.9):.2f} (we assumed {config.ROAD_FACTOR})")
    short = j[j.km_straight < 3]
    print(f"pairs under 3 km straight: median ratio {(short.km_osrm / short.km_straight).median():.2f}, "
          f"p90 {(short.km_osrm / short.km_straight).quantile(.9):.2f}")
    print(f"OSRM free-flow speed: median {(j.km_osrm / (j.minutes_osrm_freeflow / 60)).median():.1f} km/h")
