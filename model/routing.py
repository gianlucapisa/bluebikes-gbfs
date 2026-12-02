"""Van routing: deliver the 06:00 targets with a fleet of vans in one night shift (PLAN.md 4.6, D6, D15).

Input: per station b (bikes at 02:00), C (usable docks), target y, and lo/hi (the forecast interval,
used only to score plans). move = y - b: > 0 drop bikes, < 0 pick bikes up.

Depot: the station closest to the trip-weighted centre (geometric median, weights = trips last month).
Putting it on a station lets every travel time come from out/distances.parquet, so the OSRM
upgrade only has to replace that file.

One fleet plan, all vans at once (D15):
  1. Every van starts at the depot at 00:00, empty.
  2. The van whose clock is earliest moves next. Useful stations = those still short of bikes (if the
     van carries some) and those still holding extra bikes (if it has room). It picks at random among
     the RANDOM_TOP_N closest useful stations it can still serve in time, and loads/unloads
     min(what the station still needs, what the van can give/take).
     Time per stop = drive + STOP_MIN + PER_BIKE_MIN x bikes.
  3. "In time" means the van can still get back to the depot by the end of the shift. A pickup is
     allowed only if the van could then drop its whole load at the nearest short station and still
     get back. A van with nothing left to do unloads (nearest short station, or as a last resort the
     nearest station with free docks: a "forced drop") and drives back empty.
Stations never go below 0 or above C, vans never above VAN_CAPACITY (targets are inside [0, C]).

ROUTING_TRIES plans with different random seeds; plans with a van back after 06:00 are thrown out
(rare: two vans counting on the same free docks); keep the best score (PLAN.md 4.6):
    score = e x (worst-case failed pickups avoided) + f x (worst-case failed returns avoided) - lambda x bikes moved
computed at the inventories the plan actually reaches.

Usage (from the repo root):
    python -m model.routing                    # LP targets (k = config.K, no budget) on every logged morning
    python -m model.routing --date 2026-11-17 --tries 200
"""
import argparse
import time
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from model import config

SHIFT_MIN = (config.SHIFTS[0][1] - config.SHIFTS[0][0]) * 60   # 360


@dataclass
class Network:
    ids: pd.Index          # station_id, row/column order of T
    T: np.ndarray          # drive minutes, T[i, j] from i to j
    depot: int             # position of the depot station in ids
    lat: float
    lon: float


def network(ids: pd.Index) -> Network:
    """Drive-time matrix over `ids` and the depot (station nearest the trip-weighted centre)."""
    ids = pd.Index(ids)
    from model.osrm import distances
    d = distances()
    d = d[d.from_id.isin(ids) & d.to_id.isin(ids)]
    T = d.pivot(index="from_id", columns="to_id", values="minutes").reindex(index=ids, columns=ids)
    T = T.fillna(0.0).to_numpy(float)                      # diagonal is missing -> 0
    st = pd.read_parquet(config.OUT / "stations.parquet").set_index("station_id").reindex(ids)
    lat, lon = _geometric_median(st.lat.to_numpy(), st.lon.to_numpy(), st.trips_last_month.fillna(0).to_numpy(float))
    kx = 111.32 * np.cos(np.radians(lat))                  # km per degree of longitude here
    dist = np.hypot((st.lat.to_numpy() - lat) * 110.57, (st.lon.to_numpy() - lon) * kx)
    return Network(ids, T, int(np.argmin(dist)), lat, lon)


def _geometric_median(lat, lon, w, iters=200):
    """Weiszfeld's algorithm: the point minimizing the weighted sum of straight-line distances."""
    kx = 111.32 * np.cos(np.radians(lat.mean()))
    x, y = lon * kx, lat * 110.57
    px, py = np.average(x, weights=w), np.average(y, weights=w)
    for _ in range(iters):
        r = np.maximum(np.hypot(x - px, y - py), 1e-6)
        px, py = np.sum(w * x / r) / np.sum(w / r), np.sum(w * y / r) / np.sum(w / r)
    return py / 110.57, px / kx


@dataclass
class Plan:
    delivered: np.ndarray                  # net bikes added per station (negative = removed)
    stops: list = field(default_factory=list)
    clocks: list = field(default_factory=list)
    forced_drops: int = 0
    moved: int = 0                         # bikes picked up (= bikes dropped)


def build_plan(move, b, C, net: Network, rng, n_vans=config.N_VANS, cap=config.VAN_CAPACITY,
               shift=SHIFT_MIN, stop=config.STOP_MIN, per_bike=config.PER_BIKE_MIN,
               top_n=config.RANDOM_TOP_N) -> Plan:
    T, depot = net.T, net.depot
    back = T[:, depot]
    move = np.asarray(move, int)
    plan = Plan(delivered=np.zeros(len(move), int))
    pos = [depot] * n_vans
    clock = [0.0] * n_vans
    load = [0] * n_vans
    active = list(range(n_vans))

    def do(v, j, amt, kind):                    # amt > 0 drop, < 0 pick up
        arrive = clock[v] + T[pos[v], j]
        clock[v] = arrive + stop + per_bike * abs(amt)
        pos[v] = j
        load[v] -= amt
        plan.delivered[j] += amt
        plan.moved += max(0, -amt)
        plan.stops.append((v, j, kind, int(amt), arrive, clock[v], load[v]))

    def exit_min(frm, left, short, room, same_ok=True):
        """Minutes from each station in `frm` to drop `left` bikes in ONE stop at a short station
        with room for all of them, then reach the depot (just the drive home when left = 0)."""
        M = T[np.ix_(frm, short)] + back[short]
        M = np.where(room[short][None, :] >= left[:, None], M, np.inf)
        if not same_ok:
            M = np.where(frm[:, None] == short[None, :], np.inf, M)
        return np.where(left > 0, M.min(axis=1) + stop + per_bike * left, back[frm])

    while active:
        v = min(active, key=lambda i: clock[i])
        p, t, L = pos[v], clock[v], load[v]
        need = move - plan.delivered            # > 0 still short, < 0 still extra
        room = C - (b + plan.delivered)         # free docks right now
        short = np.flatnonzero(need > 0)
        extra = np.flatnonzero(need < 0) if L < cap else np.empty(0, int)

        # every action must leave the van able to unload the rest in one stop and be home by 06:00
        cand, amts = [], []
        if L > 0 and len(short):
            a = np.minimum(need[short], L)
            done = t + T[p, short] + stop + per_bike * a
            ok = done + exit_min(short, L - a, short, room, same_ok=False) <= shift
            cand.append(short[ok]); amts.append(a[ok])
        if len(extra) and len(short):
            a = np.minimum(-need[extra], cap - L)
            done = t + T[p, extra] + stop + per_bike * a
            ok = done + exit_min(extra, L + a, short, room) <= shift
            cand.append(extra[ok]); amts.append(-a[ok])
        cand = np.concatenate(cand) if cand else np.empty(0, int)

        if len(cand):
            amts = np.concatenate(amts)
            near = np.argsort(T[p, cand], kind="stable")[:top_n]
            k = near[rng.integers(len(near))]
            do(v, cand[k], int(amts[k]), "drop" if amts[k] > 0 else "pick")
            continue

        # nothing useful left in time: unload in one stop (the one the check above kept open:
        # short station with room for the whole load, shortest detour home), then go home.
        # Bikes beyond that station's target are a "forced drop".
        while load[v] > 0:
            need = move - plan.delivered
            room = C - (b + plan.delivered)
            fits = room >= load[v]
            in_time = clock[v] + T[pos[v]] + stop + per_bike * load[v] + back <= shift
            # if another van filled the planned station meanwhile, fall back to any station with docks
            for mask in ((need > 0) & fits & in_time, fits & in_time, fits, room > 0):
                pool = np.flatnonzero(mask)
                if len(pool):
                    break
            j = pool[np.argmin(T[pos[v], pool] + back[pool])]
            amt = int(min(room[j], load[v]))
            forced = amt > max(need[j], 0)
            do(v, j, amt, "forced_drop" if forced else "drop")
            plan.forced_drops += int(forced)
        arrive = clock[v] + T[pos[v], depot]
        plan.stops.append((v, depot, "depot", 0, arrive, arrive, 0))
        plan.clocks.append(arrive)
        active.remove(v)
    return plan


def score(reached, b, C, lo, hi, e=config.E_FAILED_PICKUP, cost_f=config.F_FAILED_RETURN,
          lam=config.LAMBDA_PER_BIKE, moved=0):
    """PLAN.md 4.6: worst-case failures avoided (vs leaving b) minus the cost of moving bikes."""
    fp = lambda x: np.maximum(0, hi - x)
    fr = lambda x: np.maximum(0, x - C - lo)
    return e * (fp(b) - fp(reached)).sum() + cost_f * (fr(b) - fr(reached)).sum() - lam * moved


def route(sol: pd.DataFrame, net: Network | None = None, tries=config.ROUTING_TRIES,
          seed=config.SEED, e=config.E_FAILED_PICKUP, cost_f=config.F_FAILED_RETURN,
          lam=config.LAMBDA_PER_BIKE, score_fn=None, **kw) -> dict:
    """Best of `tries` fleet plans for targets sol.y. sol: index station_id, columns b, C, y, lo, hi.
    score_fn(reached, moved) -> score replaces the robust score (e.g. the stochastic LP's expected cost)."""
    net = net or network(sol.index)
    s = sol.reindex(net.ids)
    b, C, lo, hi = (s[c].to_numpy(float) for c in ("b", "C", "lo", "hi"))
    move = (s.y - s.b).to_numpy(int)
    best, best_score, scores, late = None, -np.inf, [], 0
    for i in range(tries):
        plan = build_plan(move, b.astype(int), C.astype(int), net, np.random.default_rng(seed + i), **kw)
        if max(plan.clocks) > kw.get("shift", SHIFT_MIN) + 1e-9:   # a van back after the shift ends: not allowed
            late += 1
            continue
        sc = score_fn(b + plan.delivered, plan.moved) if score_fn else \
            score(b + plan.delivered, b, C, lo, hi, e=e, cost_f=cost_f, lam=lam, moved=plan.moved)
        scores.append(sc)
        if sc > best_score:
            best, best_score = plan, sc
    reached = pd.Series(b.astype(int) + best.delivered, index=net.ids, name="reached")
    stops = pd.DataFrame(best.stops, columns=["van", "pos", "action", "bikes", "arrive_min", "leave_min", "load_after"])
    stops.insert(1, "station_id", net.ids[stops.pos].to_numpy())
    stops["seq"] = stops.groupby("van").cumcount() + 1
    stops = stops.drop(columns="pos")
    asked = np.abs(move).sum()
    toward = np.where(np.sign(best.delivered) == np.sign(move), np.minimum(np.abs(best.delivered), np.abs(move)), 0)
    stats = {
        "bikes_moved": best.moved, "bikes_asked": int(asked // 2),
        "share_delivered": round(toward.sum() / asked, 3) if asked else 1.0,
        "stations_visited": int((best.delivered != 0).sum()), "stations_asked": int((move != 0).sum()),
        "stops": int((stops.action != "depot").sum()), "forced_drops": best.forced_drops,
        "van_minutes": round(sum(best.clocks), 1), "last_back_min": round(max(best.clocks), 1),
        "score": round(best_score, 1), "score_median_plan": round(float(np.median(scores)), 1),
        "plans_late": late,
    }
    return {"reached": reached, "stops": stops, "stats": stats, "net": net}


def check(res: dict, sol: pd.DataFrame, n_vans=config.N_VANS, cap=config.VAN_CAPACITY, shift=SHIFT_MIN):
    """Fail loudly if a plan breaks a rule (PLAN.md 4.6 step 4)."""
    r, s, st = res["reached"], sol.reindex(res["reached"].index), res["stops"]
    assert (r >= 0).all() and (r <= s.C).all(), "station outside [0, C]"
    assert r.sum() == s.b.sum(), "bikes created or lost"
    assert st.load_after.between(0, cap).all(), "van over capacity"
    assert (st.groupby("van").load_after.last() == 0).all(), "van not empty at the end"
    late = st.leave_min.max() - shift
    assert late <= 1e-9, f"van back {late:.1f} min after the end of the shift"
    assert (st.groupby("van").action.last() == "depot").all() and st.van.nunique() == n_vans


if __name__ == "__main__":
    from model import evaluate, lp
    from model.forecast import baseline
    from model.log_flows import load as load_flows

    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--tries", type=int, default=config.ROUTING_TRIES)
    ap.add_argument("--k", type=float, default=config.K)
    a = ap.parse_args()
    flows = load_flows()
    days = [date.fromisoformat(a.date)] if a.date else sorted(set(flows.date))
    fc = baseline(days[0])
    net = None
    rows = []
    for d in days:
        inst = lp.instance(d, fc)
        sol = lp.solve(inst, k=a.k, M=None)
        net = net if net is not None and net.ids.equals(sol.index) else network(sol.index)
        t0 = time.time()
        res = route(sol, net, tries=a.tries)
        check(res, sol)
        fd = flows[flows.date == d]
        out = {"date": d, "role": "tuning" if d in config.TUNING_DAYS else "test", **res["stats"],
               "secs": round(time.time() - t0, 1)}
        for name, reached in [("bluebikes", None), ("routed", res["reached"]), ("perfect", sol.y)]:
            f = evaluate.replay(evaluate.start_inventory(inst, reached), inst.C, fd)
            out[f"{name}_FP"], out[f"{name}_FR"] = round(f.failed_pickups.sum()), round(f.failed_returns.sum())
        rows.append(out)
        print(pd.DataFrame([out]).to_string(index=False, header=len(rows) == 1), flush=True)
    st = pd.read_parquet(config.OUT / "stations.parquet").set_index("station_id")
    print(f"\ndepot: {st.loc[net.ids[net.depot], 'name']} (centre {net.lat:.4f}, {net.lon:.4f})")
    t = pd.DataFrame(rows)
    test = t[t.role == "test"]
    print(f"test mornings ({len(test)}): FP/FR  Bluebikes {test.bluebikes_FP.sum()}/{test.bluebikes_FR.sum()}"
          f"  routed {test.routed_FP.sum()}/{test.routed_FR.sum()}  perfect vans {test.perfect_FP.sum()}/{test.perfect_FR.sum()}")
