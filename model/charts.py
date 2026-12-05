"""Figures for the final report (PLAN.md 12, 14). Run from the repo root:  .venv/bin/python -m model.charts

Reads results/*.csv only. The one thing it recomputes is the van routes for the example day (2026-11-17):
the stochastic LP night shift and both shifts of the ADP 2-step model. The maps need internet once, to download
street-map tiles into out/tiles/. Saves PNGs (200 dpi) in report/figures/ and
prints every number the README quotes. Comparisons use the 7 test days (role == "test") unless noted.
"""
import io
import math
import subprocess
import urllib.error
import urllib.request
from datetime import date

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D

from model import config

R = config.RESULTS
FIG = config.RESULTS.parent / "report" / "figures"
EXAMPLE_DAY = date(2026, 11, 17)

# One colour per policy family, used in every chart.
FAM = {"bluebikes": "#8a8a8a", "greedy": "#f2a600", "deterministic": "#257de0", "robust": "#f47230",
       "stochastic": "#00a383", "adaptive": "#6a4ce2", "hindsight": "#191919"}
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
NAME = {"bluebikes": "Bluebikes (no night vans)", "greedy": "Greedy (top 50 stations)",
        "lp_k0": "Deterministic LP", "lp_k1": "Robust LP (k = 1)", "lp_k2": "Robust LP (k = 2)",
        "slp": "Stochastic LP", "socp_t0.5": "Robust SOCP (τ = 0.5)", "socp_t0.25": "Robust SOCP (τ = 0.25)",
        "hindsight": "Hindsight (best possible)"}
FAMILY = {"bluebikes": "bluebikes", "greedy": "greedy", "lp_k0": "deterministic", "lp_k1": "robust",
          "lp_k2": "robust", "socp_t0.5": "robust", "socp_t0.25": "robust", "slp": "stochastic",
          "hindsight": "hindsight"}

plt.rcParams.update({
    "figure.dpi": 100, "savefig.dpi": 200, "font.size": 10, "axes.titlesize": 11, "axes.titleweight": "bold",
    "axes.titlelocation": "left", "axes.edgecolor": "#bbbbbb", "axes.labelcolor": INK2, "xtick.color": INK2,
    "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True, "legend.frameon": False,
    "text.color": INK, "lines.linewidth": 2, "lines.markersize": 7,
})
NUM = {}   # every number the README quotes, printed at the end


def col(p):
    return FAM[FAMILY.get(p, p)]


def fmt(x):
    return f"{x:,.0f}"


def save(fig, name):
    fig.savefig(FIG / name, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("saved", name)


def test(df):
    return df[df.role == "test"].set_index("policy")


# ---------------------------------------------------------------- 1–3. route maps (recomputed) on a street map
# Basemap: Esri World Light Gray Canvas (base + street/place labels), cached in out/tiles/ (not in git).
# Coordinates are drawn in web-Mercator metres so stations line up with the tiles. Vans follow streets; the lines
# are straight segments between consecutive stops, only to show the order.
TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/{layer}/MapServer/tile/{z}/{y}/{x}"
LAYERS = [("World_Light_Gray_Base", 0), ("World_Light_Gray_Reference", 0.5)]   # (layer, zorder)
TILES = config.OUT / "tiles"
E = 20037508.342789244
ATTRIB = ("Basemap: Esri World Light Gray Canvas (Esri, HERE, Garmin, © OpenStreetMap contributors). "
          "Lines join consecutive stops; vans follow streets.")
VAN_COLORS = ["#257de0", "#f2a600", "#6a4ce2", "#ee7fac"]
DROP, PICK = "#008a17", "#ec4647"


def merc(lon, lat):
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    return E * lon / 180, E / math.pi * np.log(np.tan(math.pi / 4 + np.radians(lat) / 2))


def tile(layer, z, x, y):
    from PIL import Image
    f = TILES / layer / f"{z}_{x}_{y}"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        url = TILE_URL.format(layer=layer, z=z, x=x, y=y)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "report-charts/1.0"})
            f.write_bytes(urllib.request.urlopen(req, timeout=30).read())
        except urllib.error.URLError:     # e.g. a Python build without CA certificates: use curl instead
            subprocess.run(["curl", "-sfL", "-A", "report-charts/1.0", "-o", str(f), url], check=True, timeout=60)
    return np.asarray(Image.open(io.BytesIO(f.read_bytes())).convert("RGBA"))


def basemap(ax, ext, across=14):
    """Draw tiles under ext = (x0, x1, y0, y1) in Mercator metres, about `across` tiles wide."""
    x0, x1, y0, y1 = ext
    z = int(np.clip(np.round(np.log2(2 * E * across / (x1 - x0))), 10, 17))
    n, size = 2 ** z, 2 * E / 2 ** z
    for layer, zo in LAYERS:
        for tx in range(int((x0 + E) // size), int((x1 + E) // size) + 1):
            for ty in range(int((E - y1) // size), int((E - y0) // size) + 1):
                left, top = -E + tx * size, E - ty * size
                ax.imshow(tile(layer, z, tx % n, ty), extent=(left, left + size, top - size, top), zorder=zo,
                          interpolation="lanczos")
    ax.set_xlim(x0, x1), ax.set_ylim(y0, y1)


def stations_xy(net):
    st = pd.read_parquet(config.OUT / "stations.parquet").set_index("station_id")
    st = st.loc[st.index.intersection(net.ids)].copy()
    st["x"], st["y"] = merc(st.lon, st.lat)
    return st


def extent(st, ids, pad=0.12, aspect=None):
    s = st.loc[st.index.intersection(ids)]
    x0, x1, y0, y1 = s.x.min(), s.x.max(), s.y.min(), s.y.max()
    w, h = (x1 - x0) * (1 + 2 * pad), (y1 - y0) * (1 + 2 * pad)
    if aspect:                       # widen to the requested width / height
        w, h = max(w, h * aspect), max(h, w / aspect)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2


def map_axes(ax):
    ax.set_aspect("equal")
    ax.grid(False)
    for s in ax.spines.values():
        s.set_edgecolor("#bbbbbb")
    ax.set_xticks([]), ax.set_yticks([])


def draw_routes(ax, res, net, st, vans=None, numbers=False):
    stops = res["stops"].sort_values(["van", "seq"])
    if vans is not None:
        stops = stops[stops.van.isin(vans)]
    depot = net.ids[net.depot]
    ax.scatter(st.x, st.y, s=7, c="#7a7a7a", lw=0, zorder=1, alpha=0.8)
    for v, g in stops.groupby("van"):
        ids = [depot] + [i for i, a in zip(g.station_id, g.action) if a != "depot"] + [depot]
        xs, ys = st.x.reindex(ids).to_numpy(), st.y.reindex(ids).to_numpy()
        c = VAN_COLORS[v % len(VAN_COLORS)]
        ax.plot(xs, ys, color=c, lw=1.6 if numbers else 1.3, alpha=0.9, zorder=2,
                label=f"Van {v + 1}: {(g.action != 'depot').sum()} stops, {g.bikes.clip(upper=0).abs().sum()} "
                      f"bikes picked up")
        if numbers:                                   # arrows mid-segment to show direction
            for a, b, c2, d in zip(xs[:-1], ys[:-1], xs[1:], ys[1:]):
                if math.hypot(c2 - a, d - b) > 150:
                    ax.annotate("", xy=(a + 0.55 * (c2 - a), b + 0.55 * (d - b)),
                                xytext=(a + 0.45 * (c2 - a), b + 0.45 * (d - b)),
                                arrowprops=dict(arrowstyle="-|>", color=c, lw=1.2, mutation_scale=11), zorder=2)
    vis = stops[stops.action != "depot"].copy()
    vis["sign"] = np.where(vis.action == "pick", -1, 1)
    vis["n"] = vis.bikes.abs()
    agg = vis.groupby(["station_id", "sign"]).agg(n=("n", "sum"), seq=("seq", "first")).reset_index()
    for sign, c in [(1, DROP), (-1, PICK)]:
        a = agg[agg.sign == sign]
        ax.scatter(st.x.reindex(a.station_id), st.y.reindex(a.station_id), s=14 + 10 * a.n, c=c,
                   edgecolor="white", lw=0.8, zorder=3, alpha=0.92)
    if numbers:
        for r in vis.itertuples():
            ax.annotate(f"{r.seq}", (st.x[r.station_id], st.y[r.station_id]), xytext=(5, 4),
                        textcoords="offset points", fontsize=7.5, fontweight="bold", zorder=5,
                        bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none", alpha=0.8))
    ax.scatter(st.x[depot], st.y[depot], marker="*", s=420, c=INK, edgecolor="white", lw=1.2, zorder=4)
    ax.annotate("Depot", (st.x[depot], st.y[depot]), xytext=(-12, 10), textcoords="offset points",
                fontweight="bold", ha="right", zorder=5,
                bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.85))
    return stops


def size_legend(handles=(), labels=()):
    sz = lambda n: np.sqrt(14 + 10 * n)
    extra = [Line2D([], [], ls="", marker="o", ms=sz(n), mfc=c, mec="white", label=f"{lab} ({n})")
             for c, lab in [(DROP, "Bikes dropped"), (PICK, "Bikes picked up")] for n in (3, 15)]
    extra += [Line2D([], [], ls="", marker="*", ms=14, mfc=INK, mec="white", label="Depot"),
              Line2D([], [], ls="", marker="o", ms=3, mfc="#9a9a9a", mec="none", label="Other stations")]
    return list(handles) + extra, list(labels) + [e.get_label() for e in extra]


def routes_slp():
    from model import lp, routing, stochastic
    from model.forecast import ols
    inst = lp.instance(EXAMPLE_DAY, ols(EXAMPLE_DAY))
    sol = stochastic.solve(inst, stochastic.scenario_set(config.SLP_WINDOW))
    net = routing.network(inst.index)
    res = routing.route(sol, net, score_fn=stochastic.score_fn(sol))
    return res, net


def routes_adp(net):
    """ADP 2 steps (dp2, mu = 6 as in results/adp_table_final.csv): route the night shift, replay the real morning
    up to 12:00, then route the noon shift. Same steps as model.adp.run_day."""
    from model import adp, evaluate, lp, routing, stochastic, twostage
    from model.day_experiments import replay_timed
    from model.forecast import ols
    from model.log_flows import load as load_flows
    d, epochs, mu = EXAMPLE_DAY, adp.SCHEDULES["dp2"], 6.0
    inst = lp.instance(d, ols(d))
    flows = load_flows(day=True)
    fd = flows[flows.date == d]
    shift = adp.DAY_HOURS * 60 // len(epochs)
    M_day = adp.BUDGET * adp.DAY_HOURS / 6 / len(epochs)
    Vs = adp.value_functions(adp.day_steps(inst), inst.C.to_numpy(int), epochs, mu)
    night = adp.plan(Vs[0], inst.b.to_numpy(float), inst, twostage.M1)
    res0 = routing.route(night, net, score_fn=stochastic.score_fn(night))
    x = evaluate.start_inventory(inst, res0["reached"])
    seg = fd[(fd.step >= adp.step_of(adp.H0)) & (fd.step < adp.step_of(epochs[0]))]
    rep, _ = replay_timed(x, inst.C, seg, None)
    x = rep.set_index("station_id").end.reindex(inst.index).fillna(x)
    sol = adp.plan(Vs[1], x.to_numpy(float), inst, M_day)
    res = routing.route(sol, net, score_fn=stochastic.score_fn(sol), shift=shift)
    return res0, res


def fig_map_all(res, net, st):
    s = res["stats"]
    ext = extent(st, list(res["stops"].station_id), aspect=0.95)
    fig, ax = plt.subplots(figsize=(9, 9))
    map_axes(ax)
    basemap(ax, ext)
    draw_routes(ax, res, net, st)
    h, l = size_legend(*ax.get_legend_handles_labels())
    ax.legend(h, l, loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=8.5, labelspacing=1.0)
    ax.set_title("1. Stochastic LP night shift, Tue 2026-11-17 (4 vans × 20 bikes, 00:00–06:00)")
    ax.text(0, -0.02, f"{s['bikes_moved']} bikes moved at {s['stations_visited']} stations, {s['van_minutes']:,.0f} "
            f"van-minutes, {s['share_delivered']:.0%} of the planned moves delivered.\n{ATTRIB}",
            transform=ax.transAxes, fontsize=8, color=INK2, va="top")
    save(fig, "01_routes_slp_night.png")


def fig_map_one_van(res, net, st, van):
    stops = res["stops"]
    g = stops[stops.van == van].sort_values("seq")
    depot = net.ids[net.depot]
    ext = extent(st, list(g.station_id) + [depot], pad=0.1, aspect=1.0)
    fig = plt.figure(figsize=(14, 7.6))
    ax = fig.add_axes([0.0, 0.08, 0.56, 0.84])
    map_axes(ax)
    basemap(ax, ext)
    draw_routes(ax, res, net, st, vans=[van], numbers=True)
    ax.legend(*size_legend(*ax.get_legend_handles_labels()), loc="lower left", fontsize=8, framealpha=0.9,
              frameon=True, edgecolor="none")
    ax.set_title(f"2. One van up close: van {van + 1} of the stochastic LP plan, night of 2026-11-17")
    ax.text(0, -0.015, "Numbers = stop order. " + ATTRIB, transform=ax.transAxes, fontsize=7.5, color=INK2, va="top")

    a2 = fig.add_axes([0.62, 0.50, 0.37, 0.38])
    t = np.r_[0, g.arrive_min.to_numpy()] / 60
    load = np.r_[0, g.load_after.to_numpy()]
    a2.step(t, load, where="post", color=VAN_COLORS[van], lw=1.8)
    v = g[g.action != "depot"]
    a2.scatter(v.arrive_min / 60, v.load_after, c=np.where(v.action == "pick", PICK, DROP), s=22, zorder=3,
               edgecolor="white", lw=0.6)
    a2.axhline(config.VAN_CAPACITY, color=INK2, ls="--", lw=1)
    a2.text(0.05, config.VAN_CAPACITY + 0.6, f"van capacity {config.VAN_CAPACITY}", fontsize=8, color=INK2)
    a2.set_xlim(0, 6.1), a2.set_ylim(0, config.VAN_CAPACITY + 3)
    a2.set_xticks(range(7), [f"{h:02d}:00" for h in range(7)])
    a2.set_ylabel("Bikes on the van")
    a2.set_title("Bikes on board through the night", fontsize=10)

    picked, dropped = -v.bikes.clip(upper=0).sum(), v.bikes.clip(lower=0).sum()
    busy = (v.leave_min - v.arrive_min).sum()
    back = g.arrive_min.iloc[-1]
    a3 = fig.add_axes([0.62, 0.08, 0.37, 0.30])
    a3.axis("off")
    txt = (f"Van {van + 1} in numbers\n\n"
           f"  {len(v)} stops: {(v.action == 'pick').sum()} pick-ups, {(v.action != 'pick').sum()} drop-offs\n"
           f"  {picked} bikes picked up, {dropped} dropped off\n"
           f"  {busy / 60:.1f} h loading and unloading, {(back - busy) / 60:.1f} h driving\n"
           f"  back at the depot at {int(back // 60):02d}:{int(back % 60):02d}\n\n"
           "It fills up at overfull stations (red), empties at stations\n"
           "that will run out of bikes (green), and repeats: the load\n"
           "goes up and down between 0 and 20 all night.")
    a3.text(0, 1, txt, va="top", fontsize=9.5, color=INK, family="monospace")
    NUM["one_van"] = {"van": van + 1, "stops": len(v), "picks": int((v.action == "pick").sum()), "picked": picked,
                      "dropped": dropped, "busy_h": busy / 60, "back_min": back}
    save(fig, "02_routes_one_van.png")


def fig_map_van_card(res, net, st, van, name):
    """Compact one-van figure for the report: numbered route on the map, bikes on board below."""
    stops = res["stops"]
    g = stops[stops.van == van].sort_values("seq")
    v = g[g.action != "depot"]
    depot = net.ids[net.depot]
    ext = extent(st, list(g.station_id) + [depot], pad=0.1, aspect=1.0)
    fig = plt.figure(figsize=(6.4, 8.4))
    ax = fig.add_axes([0.02, 0.30, 0.96, 0.62])
    map_axes(ax)
    basemap(ax, ext)
    draw_routes(ax, res, net, st, vans=[van], numbers=True)
    picked, dropped = -v.bikes.clip(upper=0).sum(), v.bikes.clip(lower=0).sum()
    back = g.arrive_min.iloc[-1]
    ax.set_title(f"Van {van + 1}: {len(v)} stops, {picked} bikes picked up and {dropped} dropped,\n"
                 f"back at the depot at {int(back // 60):02d}:{int(back % 60):02d} (numbers = stop order)",
                 fontsize=10.5)
    a2 = fig.add_axes([0.11, 0.06, 0.85, 0.17])
    t = np.r_[0, g.arrive_min.to_numpy()] / 60
    load = np.r_[0, g.load_after.to_numpy()]
    a2.step(t, load, where="post", color=VAN_COLORS[van], lw=1.8)
    a2.scatter(v.arrive_min / 60, v.load_after, c=np.where(v.action == "pick", PICK, DROP), s=20, zorder=3,
               edgecolor="white", lw=0.6)
    a2.axhline(config.VAN_CAPACITY, color=INK2, ls="--", lw=1)
    a2.text(0.05, config.VAN_CAPACITY + 0.8, f"capacity {config.VAN_CAPACITY}", fontsize=8, color=INK2)
    a2.set_xlim(0, 6.1), a2.set_ylim(0, config.VAN_CAPACITY + 4)
    a2.set_xticks(range(7), [f"{h:02d}:00" for h in range(7)])
    a2.set_ylabel("Bikes on van", fontsize=9)
    fig.text(0.02, 0.005, ATTRIB, fontsize=6.5, color=INK2)
    NUM[f"van_card_{van + 1}"] = {"stops": len(v), "picks": int((v.action == "pick").sum()), "picked": picked,
                                  "dropped": dropped, "back_min": back,
                                  "full_times": int((v.load_after == config.VAN_CAPACITY).sum())}
    save(fig, name)


def fig_map_adp(res0, res, net, st):
    ids = list(res0["stops"].station_id) + list(res["stops"].station_id)
    ext = extent(st, ids, pad=0.06, aspect=0.9)
    fig, axs = plt.subplots(1, 2, figsize=(15, 8.6))
    for ax, r, title in [(axs[0], res0, "Step 1: night shift 00:00–06:00"),
                         (axs[1], res, "Step 2: noon shift 12:00–18:00 (re-planned at 12:00)")]:
        map_axes(ax)
        basemap(ax, ext)
        draw_routes(ax, r, net, st)
        s = r["stats"]
        ax.set_title(title, fontsize=11)
        ax.legend(loc="upper left", fontsize=8, frameon=True, framealpha=0.9, edgecolor="none")
        ax.text(0, -0.015, f"{s['bikes_moved']} bikes moved at {s['stations_visited']} stations, "
                f"{s['van_minutes']:,.0f} van-minutes", transform=ax.transAxes, fontsize=9, color=INK2, va="top")
    h, l = size_legend()
    fig.legend(h, l, loc="lower center", ncol=6, fontsize=8.5, bbox_to_anchor=(0.5, -0.01))
    fig.suptitle("3. Adaptive model (ADP, 2 steps), Tue 2026-11-17: the same 4 vans decide twice",
                 x=0.01, ha="left", fontweight="bold", fontsize=12)
    fig.text(0.01, -0.035, ATTRIB, fontsize=8, color=INK2)
    fig.tight_layout(rect=(0, 0.04, 1, 0.97))
    NUM["map_adp"] = {"night": {k: res0["stats"][k] for k in ("bikes_moved", "stations_visited", "van_minutes")},
                      "noon": {k: res["stats"][k] for k in ("bikes_moved", "stations_visited", "van_minutes")}}
    save(fig, "03_routes_adp_two_steps.png")


def fig_routes():
    res, net = routes_slp()
    st = stations_xy(net)
    NUM["map_slp"] = {k: res["stats"][k] for k in ("bikes_moved", "stations_visited", "van_minutes",
                                                   "share_delivered")}
    fig_map_all(res, net, st)
    fig_map_one_van(res, net, st, van=0)
    fig_map_van_card(res, net, st, van=1, name="14_route_van2.png")
    fig_map_van_card(res, net, st, van=2, name="15_route_van3.png")
    res0, r = routes_adp(net)
    fig_map_adp(res0, r, net, st)


# ---------------------------------------------------------------- 2. morning comparison
def fig_morning():
    t = test(pd.read_csv(R / "main_table.csv"))
    order = ["bluebikes", "greedy", "lp_k0", "lp_k1", "slp"]
    bb = t.loc["bluebikes", "failure_cost"]
    fig, ax = plt.subplots(figsize=(8, 3.8))
    y = np.arange(len(order))[::-1]
    v = t.loc[order, "failure_cost"]
    ax.barh(y, v, color=[col(p) for p in order], height=0.62)
    for yi, p in zip(y, order):
        pct = "" if p == "bluebikes" else f"  ({v[p] / bb - 1:+.0%} vs Bluebikes)".replace("-", "−")
        ax.text(v[p] + 60, yi, fmt(v[p]) + pct, va="center", fontsize=9)
    hs = t.loc["hindsight", "failure_cost"]
    ax.axvline(hs, color=FAM["hindsight"], ls="--", lw=1.4)
    ax.text(hs + 60, y[0] + 0.62, f"Best possible (hindsight): {fmt(hs)}", fontsize=9, va="bottom")
    ax.set_yticks(y, [NAME[p] for p in order])
    ax.set_xlim(0, bb * 1.32)
    ax.set_ylim(-0.6, len(order) + 0.05)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Failure cost, 7 test mornings 06–10  (3 × failed pickups + failed returns)")
    ax.set_title("Morning rush: night rebalancing with each policy")
    NUM["morning"] = t.loc[order + ["hindsight"], ["failed_pickups", "failed_returns", "failure_cost",
                                                   "failure_cost_vs_bluebikes", "bikes_moved", "cost"]]
    save(fig, "04_morning_policies.png")


# ---------------------------------------------------------------- 3. full-day ladder
def day_ladder():
    d = test(pd.read_csv(R / "day_table_all_cases.csv")).total_cost
    a = test(pd.read_csv(R / "adp_table_final.csv")).objective
    rows = [("Bluebikes", "bluebikes", d["bluebikes"], 1), ("Deterministic LP", "deterministic", d["lp_k0"], 1),
            ("Robust LP (k = 1)", "robust", d["lp_k1"], 1), ("Stochastic LP", "stochastic", d["slp"], 1),
            ("2-step, deterministic (EV)", "deterministic", d["twostage_ev_t2+mid"], 2),
            ("2-step, stochastic", "stochastic", d["twostage_t2+mid"], 2)]
    rows += [(f"ADP, {n} step{'s' * (n > 1)}", "adaptive", a[f"dp{n}"], n) for n in (1, 2, 3, 4)]
    return pd.DataFrame(rows, columns=["label", "family", "objective", "steps"])


def fig_day():
    L = day_ladder()
    ref = L.objective[L.label.str.startswith("Robust LP")].iloc[0]
    L["vs_robust"] = L.objective / ref - 1
    fig, ax = plt.subplots(figsize=(8.5, 5))
    y = np.arange(len(L))[::-1]
    ax.barh(y, L.objective, color=[FAM[f] for f in L.family], height=0.62,
            hatch=["//" if s > 1 else "" for s in L.steps], edgecolor="white", lw=0)
    for yi, r in zip(y, L.itertuples()):
        lab = fmt(r.objective) + ("   reference" if r.vs_robust == 0 else f"   {r.vs_robust:+.1%}".replace("-", "−"))
        ax.text(r.objective + 150, yi, lab, va="center", fontsize=9)
    ax.axvline(ref, color=INK2, lw=1, ls=":")
    ax.set_yticks(y, L.label)
    ax.set_xlim(36000, 48500)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: fmt(v)))
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Full objective, 7 test days 06–24  (3 × failed pickups + failed returns + $1 per bike moved)\n"
                  "axis starts at 36,000 to show the differences; % = change vs the 1-step robust LP")
    ax.set_title("Full day: from one night decision to re-deciding during the day")
    ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, fc="#bbbbbb", hatch="//", ec="white"),
                       plt.Rectangle((0, 0), 1, 1, fc="#bbbbbb")],
              labels=["re-plans during the day (vans also work by day)", "night shift only"], loc="lower right",
              fontsize=8.5)
    NUM["day"] = L
    save(fig, "05_full_day_ladder.png")


# ---------------------------------------------------------------- 4. value of deciding more often
def fig_epochs():
    L = day_ladder()
    adp = L[L.family == "adaptive"]
    fig, ax = plt.subplots(figsize=(7, 4.2))
    ax.plot(adp.steps, adp.objective, "-o", color=FAM["adaptive"], label="ADP (value-function look-ahead)")
    for r in adp.itertuples():
        dx, dy, ha = {1: (10, -6, "left"), 2: (-9, -15, "right")}.get(r.steps, (10, 6, "left"))
        ax.annotate(fmt(r.objective), (r.steps, r.objective), xytext=(dx, dy), textcoords="offset points",
                    fontsize=9, ha=ha)
    for lab, fam, dx, dy in [("2-step, stochastic", "stochastic", 10, -10), ("2-step, deterministic (EV)",
                                                                           "deterministic", 8, 2),
                             ("Stochastic LP", "stochastic", 8, 2)]:
        r = L[L.label == lab].iloc[0]
        mk = "D" if r.steps > 1 else "s"
        ax.plot(r.steps, r.objective, mk, color=FAM[fam], ms=8, mec="white", mew=1.2)
        ax.annotate(f"{lab}: {fmt(r.objective)}", (r.steps, r.objective), xytext=(dx, dy),
                    textcoords="offset points", fontsize=8.5, color=INK2, va="center")
    ax.set_xticks([1, 2, 3, 4], ["1\n(night only)", "2\n(+12:00)", "3\n(+11, 15:00)", "4\n(+10, 13, 16:00)"])
    ax.set_xlim(0.7, 4.6)
    ax.set_xlabel("Decisions per day (night shift + day shifts)")
    ax.set_ylabel("Full objective, 7 test days 06–24")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: fmt(v)))
    ax.set_title("Value of deciding more often (2–4 steps share the same 6 h of day van time)")
    ax.legend(loc="upper right", fontsize=8.5)
    save(fig, "06_decision_epochs.png")


# ---------------------------------------------------------------- 5. failures saved by protection
def fig_protection():
    m = test(pd.read_csv(R / "main_table.csv"))
    s = test(pd.read_csv(R / "socp_table.csv"))
    rr = test(pd.read_csv(R / "robust_real.csv"))
    f = {p: m.loc[p, "failed_pickups"] + m.loc[p, "failed_returns"] for p in ("bluebikes", "lp_k0", "lp_k1", "slp")}
    mv = {p: m.loc[p, "bikes_moved"] for p in ("lp_k0", "lp_k1", "slp")}
    for p in ("socp_t0.5", "socp_t0.25"):
        f[p] = s.loc[p, "FP_0610"] + s.loc[p, "FR_0610"]
        mv[p] = s.loc[p, "moved"]
    pols = ["lp_k1", "socp_t0.5", "socp_t0.25", "slp"]
    T = pd.DataFrame({"failures": [f[p] for p in pols], "moved": [mv[p] for p in pols]}, index=pols)
    T["avoided_vs_det"] = f["lp_k0"] - T.failures
    T["avoided_vs_bb"] = f["bluebikes"] - T.failures
    T["extra_moved"] = T.moved - mv["lp_k0"]
    T["per_extra_bike"] = T.avoided_vs_det / T.extra_moved
    T["share_failing"] = rr.loc[pols, "share_failing"]
    NUM["protection"] = T
    NUM["protection_ref"] = {"bluebikes": f["bluebikes"], "lp_k0": f["lp_k0"], "lp_k0_moved": mv["lp_k0"],
                             "lp_k0_share_failing": rr.loc["lp_k0", "share_failing"]}

    fig, axs = plt.subplots(3, 2, figsize=(11, 9.5))
    y = np.arange(len(pols))[::-1]
    shade = {"lp_k1": 1.0, "socp_t0.5": 0.75, "socp_t0.25": 0.5, "slp": 1.0}
    colors = [matplotlib.colors.to_rgba(col(p), shade[p]) for p in pols]

    def bars(ax, vals, title, lab, inside=False, xmax=None):
        ax.barh(y, vals, color=colors, height=0.6)
        for yi, v in zip(y, vals):
            if inside:
                ax.text(v - abs(vals).max() * 0.02, yi, lab(v), va="center", ha="right", fontsize=8.5, color="white",
                        fontweight="bold")
            else:
                ax.text(v + abs(vals).max() * 0.02, yi, lab(v), va="center", fontsize=8.5)
        ax.set_yticks(y, [NAME[p] for p in pols])
        ax.set_xlim(0, xmax or abs(vals).max() * 1.75)
        ax.grid(axis="y", visible=False)
        ax.set_title(title, fontsize=10)

    bars(axs[0, 0], T.avoided_vs_det.values, "Failures avoided vs deterministic LP",
         lambda v: f"{fmt(v)}  ({v / 7:.0f} per morning)")
    bars(axs[0, 1], T.avoided_vs_bb.values, "Failures avoided vs Bluebikes",
         lambda v: f"{fmt(v)}  ({v / 7:.0f} per morning)")
    bars(axs[1, 0], T.extra_moved.values, "Extra bikes moved vs deterministic LP",
         lambda v: f"+{fmt(v)}  (+{v / 7:.0f} per night)")
    bars(axs[1, 1], T.per_extra_bike.values, "Failures avoided per extra bike moved", lambda v: f"{v:.2f}")
    bars(axs[2, 0], T.share_failing.values * 100, "Station-mornings with a failure (%)",
         lambda v: f"{v:.1f}%", inside=True, xmax=30)
    ref = rr.loc["lp_k0", "share_failing"] * 100
    axs[2, 0].axvline(ref, color=col("lp_k0"), ls="--", lw=1.3)
    axs[2, 0].text(ref + 0.4, y[0] + 0.45, f"deterministic LP\n{ref:.1f}%", fontsize=8, color=INK2, va="center")
    for ax in axs[:2, :].flat:
        ax.set_xlabel("count, 7 test mornings 06–10")
    axs[1, 1].set_xlabel("failures per bike")
    axs[2, 0].set_xlabel("share of station-mornings (test)")
    ax = axs[2, 1]
    ax.axis("off")
    ax.text(0, 0.95, "Read this as failure counts, not cost", fontweight="bold", va="top")
    ax.text(0, 0.80,
            "A failure = one rider who could not take a bike\n(failed pickup) or could not return one (failed "
            "return),\ncounted once each, without the 3 : 1 weights and\nwithout the $1 per bike moved.\n\n"
            f"Reference, 7 test mornings:\n  Bluebikes          {fmt(f['bluebikes'])} failures\n"
            f"  Deterministic LP   {fmt(f['lp_k0'])} failures, {fmt(mv['lp_k0'])} bikes moved",
            va="top", fontsize=9, color=INK2, family="monospace")
    fig.suptitle("Failures saved by protecting against forecast uncertainty (06–10, 7 test mornings)",
                 x=0.01, ha="left", fontweight="bold", fontsize=11.5)
    fig.tight_layout()
    save(fig, "07_failures_saved_by_protection.png")


# ---------------------------------------------------------------- 6. stress test
def fig_stress():
    t = pd.read_csv(R / "robust_stress.csv")
    t = t[t.role == "test"]
    pols = ["lp_k0", "lp_k1", "socp_t0.5", "slp"]
    ls = {"lp_k0": "-", "lp_k1": "-", "socp_t0.5": "--", "slp": "-"}
    mk = {"lp_k0": "o", "lp_k1": "s", "socp_t0.5": "^", "slp": "D"}
    fig, axs = plt.subplots(1, 3, figsize=(13, 4.2))
    for ax, metric, title in [(axs[0], "mean", "Mean cost per morning"),
                              (axs[1], "cvar95", "CVaR95: average of the worst 5% of mornings")]:
        for p in pols:
            g = t[t.policy == p]
            ax.plot(g.sigma, g[metric], ls=ls[p], marker=mk[p], color=col(p), label=NAME[p], ms=5)
        ax.set_title(title, fontsize=10)
        ax.set_xlabel("Forecast error added, σ (× station forecast s.d.)")
        ax.set_ylabel("Full objective per morning 06–10")
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: fmt(v)))
    ax = axs[2]
    base = t[t.policy == "lp_k0"].set_index("sigma").cvar95
    for p in pols[1:]:
        g = t[t.policy == p].set_index("sigma").cvar95
        ax.plot(g.index, g - base, ls=ls[p], marker=mk[p], color=col(p), label=NAME[p], ms=5)
    ax.axhline(0, color=col("lp_k0"), lw=1.5)
    ax.set_title("CVaR95 minus deterministic LP (flat = parallel)", fontsize=10)
    ax.set_xlabel("Forecast error added, σ")
    ax.set_ylabel("Difference per morning")
    axs[0].legend(fontsize=8.5, loc="upper left")
    fig.suptitle("Robustness under forecast error: all curves rise together (7 test mornings × draws)", x=0.01,
                 ha="left", fontweight="bold", fontsize=11.5)
    fig.tight_layout()
    NUM["stress"] = t.pivot(index="sigma", columns="policy", values=["mean", "cvar95"])
    save(fig, "08_stress_forecast_error.png")


# ---------------------------------------------------------------- 7. fleet size
def fig_fleet():
    s = pd.read_csv(R / "sweeps.csv")
    s = s[s.sweep == "vans"]
    v = pd.read_csv(R / "sweep_vans.csv").groupby(["value", "policy"])[["failed_pickups", "failed_returns"]].sum()
    v = (3 * v.failed_pickups + v.failed_returns).rename("fc").reset_index()
    bb = test(pd.read_csv(R / "main_table.csv")).loc["bluebikes", "failure_cost"]
    fig, ax = plt.subplots(figsize=(7, 4.2))
    for p, fam, lab in [("ours", "robust", "Robust LP k = 1 (ours)"), ("greedy", "greedy", "Greedy (top 50)")]:
        g = s[s.policy == p]
        ax.plot(g.value, g.failure_cost, "-o", color=FAM[fam], label=lab)
        for r in g.itertuples():
            ax.annotate(f"{fmt(r.failure_cost)}\n({r.failure_cost / bb - 1:+.0%})".replace("-", "−"), (r.value, r.failure_cost),
                        xytext=(0, 9 if p == "greedy" else -26), textcoords="offset points", ha="center",
                        fontsize=8)
    ax.axhline(bb, color=FAM["bluebikes"], ls="--", lw=1.3)
    ax.text(8.3, bb, f"Bluebikes\n{fmt(bb)}", va="center", fontsize=8.5, color=INK2)
    ax.set_xticks([2, 4, 6, 8])
    ax.set_xlim(1.5, 9.2)
    ax.set_ylim(3800, 8000)
    ax.set_xlabel("Number of night vans (6-hour shift, 20 bikes each)")
    ax.set_ylabel("Failure cost, 7 test mornings 06–10")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: fmt(v)))
    ax.set_title("Fleet size: more vans help only with a good plan")
    ax.legend(loc="lower left", fontsize=8.5)
    NUM["fleet"] = s.set_index(["policy", "value"])[["failure_cost", "failure_cost_vs_bluebikes", "bikes_moved"]]
    NUM["fleet_check_sweep_vans"] = v
    save(fig, "09_fleet_size.png")


# ---------------------------------------------------------------- 8. how much protection
def fig_ushapes():
    k = pd.read_csv(R / "sweep_k.csv")
    k["fc"] = 3 * k.failed_pickups + k.failed_returns
    k = k.groupby("value")[["fc", "cost", "bikes_moved"]].sum()
    s = pd.read_csv(R / "socp_table.csv")
    fig, axs = plt.subplots(1, 3, figsize=(13, 4))
    ax = axs[0]
    ax.plot(k.index, k.fc, "-o", color=FAM["robust"], label="Failure cost")
    ax.plot(k.index, k.cost, "--s", color=FAM["robust"], alpha=0.6, label="Full objective (+ $1 per bike)")
    for x in k.index:
        ax.annotate(fmt(k.fc[x]), (x, k.fc[x]), xytext=(0, -15), textcoords="offset points", ha="center", fontsize=8)
        ax.annotate(fmt(k.cost[x]), (x, k.cost[x]), xytext=(0, 8), textcoords="offset points", ha="center",
                    fontsize=8)
    ax.set_xticks([0, 1, 2], ["k = 0\n(deterministic)", "k = 1", "k = 2"])
    ax.set_xlim(-0.4, 2.4)
    ax.set_ylim(4700, 8100)
    ax.set_title("Robust LP: interval width k\n06–10, 7 test mornings", fontsize=10)
    ax.set_ylabel("Cost")
    ax.legend(fontsize=8, loc="upper center")
    for ax, role, title in [(axs[1], "tuning", "Robust SOCP: budget τ, full day\n3 tuning days (used to choose τ)"),
                            (axs[2], "test", "Robust SOCP: budget τ, full day\n7 test days (check)")]:
        g = s[(s.role == role) & s.policy.str.startswith("socp")].copy()
        g["tau"] = g.policy.str[6:].astype(float)
        g = g.sort_values("tau")
        ax.plot(g.tau, g.obj_day, "-o", color=FAM["robust"])
        best = g.loc[g.obj_day.idxmin()]
        off = {0.1: (2, 9, "center"), 0.25: (8, -12, "left"), 0.5: (8, -4, "left")}
        for r in g.itertuples():
            dx, dy, ha = off.get(r.tau, (0, 8, "center"))
            ax.annotate(fmt(r.obj_day), (r.tau, r.obj_day), xytext=(dx, dy), textcoords="offset points", ha=ha,
                        fontsize=8, fontweight="bold" if r.tau == 0.5 else "normal")
        lo, hi = g.obj_day.min(), g.obj_day.max()
        ax.set_ylim(lo - 0.08 * (hi - lo), hi + 0.1 * (hi - lo))
        det = s[(s.role == role) & (s.policy == "lp_k0")].obj_day.iloc[0]
        ax.axhline(det, color=FAM["deterministic"], ls="--", lw=1.2)
        ax.text(2.05, det, f"deterministic LP\n{fmt(det)}", fontsize=8, color=INK2, va="center")
        ax.axvline(0.5, color=INK2, ls=":", lw=1)
        ax.set_xlabel("τ (chosen: 0.5)")
        ax.set_title(title, fontsize=10)
        ax.set_xlim(0, 2.6)
        NUM[f"tau_{role}"] = g.set_index("tau").obj_day.to_dict() | {"det": det, "best": best.tau}
    for ax in axs:
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: fmt(v)))
    axs[1].set_ylabel("Full objective 06–24")
    fig.suptitle("How much to protect: too little and too much both cost more", x=0.01, ha="left",
                 fontweight="bold", fontsize=11.5)
    fig.tight_layout()
    NUM["k"] = k
    save(fig, "10_how_much_protection.png")


# ---------------------------------------------------------------- 9. Benders
def fig_benders():
    fig, ax = plt.subplots(figsize=(8, 4.4))
    for f, lab, c in [("benders_plain_2026-11-17_5s.csv", "Plain Benders", FAM["bluebikes"]),
                      ("benders_inout_2026-11-17_5s.csv", "In-out (stabilised) Benders", FAM["stochastic"])]:
        b = pd.read_csv(R / f)
        ax.plot(b.iter, b.upper, color=c, lw=1.6, label=f"{lab}: upper bound (best plan found)")
        ax.plot(b.iter, b.lower, color=c, lw=1.6, ls="--", label=f"{lab}: lower bound")
        NUM[f"benders_{lab}"] = {"iters": len(b), "lower": b.lower.iloc[-1], "upper": b.upper.iloc[-1],
                                 "gap": b.gap.iloc[-1], "secs": b.secs.iloc[-1],
                                 "gap_at_10": b.gap[b.iter == 10].iloc[0]}
    ax.set_ylim(3200, 7000)
    ax.set_xlabel("Iteration")
    ax.set_ylabel("Two-stage objective (5 scenarios)")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: fmt(v)))
    ax.set_title("Benders decomposition, 2026-11-17, 5 scenarios")
    ax.legend(fontsize=8.5, loc="upper right")
    save(fig, "11_benders_convergence.png")


# ---------------------------------------------------------------- extra 10. VSS / EVPI
def fig_vss():
    v = pd.read_csv(R / "vss_evpi_all.csv")
    v = v[v.role == "test"].reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    x = np.arange(len(v))
    pts = [("no_moves", "No night moves", FAM["bluebikes"], "o"),
           ("EEV", "Plan for the average day (EEV)", FAM["deterministic"], "s"),
           ("RP", "Stochastic LP (RP)", FAM["stochastic"], "D"),
           ("WS", "Perfect foresight (WS)", FAM["hindsight"], "v")]
    for xi in x:
        ax.plot([xi, xi], [v.WS[xi], v.no_moves[xi]], color=GRID, lw=3, zorder=1)
    for c, lab, colr, m in pts:
        ax.scatter(x, v[c], color=colr, marker=m, s=45, label=lab, zorder=3, edgecolor="white", lw=0.8)
    ax.set_xticks(x, pd.to_datetime(v.date).dt.strftime("%a\n%b %d"))
    ax.set_ylabel("Expected cost over 245 scenarios, 06–10")
    vss, evpi = v.VSS.sum() / v.EEV.sum(), v.EVPI.sum() / v.RP.sum()
    ax.set_title("Value of the stochastic solution (EEV → RP) and of perfect information (RP → WS)")
    ax.text(0, -0.25, f"Test days, in-sample: VSS = {fmt(v.VSS.sum())} ({vss:.1%} of EEV), "
            f"EVPI = {fmt(v.EVPI.sum())} ({evpi:.1%} of RP).", transform=ax.transAxes, fontsize=8.5, color=INK2)
    ax.legend(fontsize=8, loc="upper left", ncol=2)
    ax.set_ylim(0, v.no_moves.max() * 1.25)
    NUM["vss"] = {"VSS": v.VSS.sum(), "EEV": v.EEV.sum(), "vss_pct": vss, "EVPI": v.EVPI.sum(), "RP": v.RP.sum(),
                  "evpi_pct": evpi, "vss_days_positive": int((v.VSS > 0).sum())}
    save(fig, "12_vss_evpi.png")


# ---------------------------------------------------------------- extra 11. morning vs evening
def fig_when():
    d = test(pd.read_csv(R / "day_table_all_cases.csv"))
    order = [("bluebikes", "Bluebikes", "bluebikes"), ("lp_k0", "Deterministic LP", "deterministic"),
             ("lp_k1", "Robust LP (k = 1)", "robust"), ("slp", "Stochastic LP", "stochastic"),
             ("twostage_ev_t2+mid", "2-step, deterministic (EV)", "deterministic"),
             ("twostage_t2+mid", "2-step, stochastic", "stochastic")]
    fig, ax = plt.subplots(figsize=(8.5, 4))
    y = np.arange(len(order))[::-1]
    for yi, (p, lab, fam) in zip(y, order):
        r = d.loc[p]
        mv = r.night_moved + r.midday_moved
        ax.barh(yi, r.cost_morning, color=FAM[fam], height=0.6)
        ax.barh(yi, r.cost_evening, left=r.cost_morning, color=FAM[fam], alpha=0.45, height=0.6,
                edgecolor="white", lw=2)
        ax.barh(yi, mv, left=r.failure_cost, color="white", hatch="////", height=0.6, edgecolor="#999999", lw=0.8)
        ax.text(r.total_cost + 400, yi, f"{r.cost_evening / r.failure_cost:.0%} after 10:00",
                va="center", fontsize=8.5)
    ax.set_yticks(y, [o[1] for o in order])
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, 55000)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: fmt(v)))
    ax.set_xlabel("Full objective, 7 test days")
    ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, fc="#777777"),
                       plt.Rectangle((0, 0), 1, 1, fc="#777777", alpha=0.45),
                       plt.Rectangle((0, 0), 1, 1, fc="white", hatch="////", ec="#999999")],
              labels=["failure cost 06–10", "failure cost 10–24", "$1 per bike moved (night + day)"],
              loc="upper center", bbox_to_anchor=(0.45, -0.17), ncol=3, fontsize=8.5)
    ax.set_title("Where the day's cost comes from: most failures happen after the morning\n"
                 "(% = share of the failure cost that falls after 10:00)")
    NUM["when"] = (d.cost_evening / d.failure_cost)
    save(fig, "13_morning_vs_rest_of_day.png")


if __name__ == "__main__":
    FIG.mkdir(parents=True, exist_ok=True)
    for f in (fig_routes, fig_morning, fig_day, fig_epochs, fig_protection, fig_stress, fig_fleet, fig_ushapes,
              fig_benders, fig_vss, fig_when):
        f()
    pd.set_option("display.width", 200, "display.max_columns", 30)
    for k, v in NUM.items():
        print(f"\n== {k}\n{v}")
