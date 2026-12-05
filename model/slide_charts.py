"""Simplified charts for the 5-minute presentation. Run from the repo root:  .venv/bin/python -m model.slide_charts

Reads results/*.csv only (7 test days, role == "test"); no experiment is re-run. Each chart is drawn at the size it
has on the slide (inches), so font sizes here are the point sizes the audience sees. Charts that build up on
a click are saved as numbered steps (..._1.png, ..._2.png) with identical axes, stacked in the deck.
Saves PNGs in presentation/figures/ and prints every number a slide quotes.
"""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import FancyBboxPatch, Rectangle

from model import config
from model.charts import FAM

R = config.RESULTS
FIG = config.RESULTS.parent / "presentation" / "figures"
INK, MUTED, LIGHT = "#191919", "#6b6b6b", "#d9d9d9"
W, H = 12.1, 4.9      # chart area on the slide, inches

plt.rcParams.update({
    "font.family": "Arial", "font.size": 18, "text.color": INK, "axes.edgecolor": LIGHT,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "axes.grid": False, "mathtext.fontset": "stixsans", "savefig.dpi": 200, "figure.dpi": 100,
})
NUM = {}


def fmt(x):
    return f"{x:,.0f}"


def pct(x):
    return f"{x:+.0%}".replace("-", "−")


def save(fig, name):
    fig.savefig(FIG / name, facecolor="white")   # no bbox_inches: every step keeps the same frame
    plt.close(fig)
    print("saved", name)


def test(f):
    df = pd.read_csv(R / f)
    return df[df.role == "test"].set_index("policy")


# ---------------------------------------------------------------- slide 2: a day at a station
def problem_timeline():
    m = test("main_table.csv")
    fp, fr = m.loc["bluebikes", "failed_pickups"] / 7, m.loc["bluebikes", "failed_returns"] / 7
    NUM["problem"] = {"failed_pickups_per_morning": fp, "failed_returns_per_morning": fr, "total": fp + fr}
    for step in (1, 2):
        fig = plt.figure(figsize=(W, H))
        ax = fig.add_axes([0.04, 0.16, 0.92, 0.80])
        ax.set_xlim(0, 24), ax.set_ylim(0, 10)
        ax.set_yticks([])
        ax.set_xticks(range(0, 25, 3), [f"{h:02d}:00" for h in range(0, 25, 3)], color=MUTED, fontsize=16)
        ax.tick_params(length=0)
        ax.axhline(0, color=LIGHT, lw=1.5)
        # the morning rush: where riders fail
        ax.add_patch(Rectangle((6, 0), 4, 6.2, color=INK))
        ax.text(8, 3.1, f"≈{round(fp + fr, -1):,.0f}", ha="center", va="center", color="white", fontsize=44, fontweight="bold")
        ax.text(10.4, 5.2, "riders every weekday morning\nfind a station empty or full",
                va="top", fontsize=20, fontweight="bold")
        ax.text(10.4, 2.6, f"{fp:.0f} find no bike  ·  {fr:.0f} find no free dock", va="top", fontsize=16,
                color=MUTED)
        ax.text(8, 6.6, "Morning rush 06–10", ha="center", fontsize=16, color=MUTED)
        if step == 2:   # the unused night
            ax.add_patch(Rectangle((0, 0), 6, 9.3, facecolor="white", edgecolor=FAM["bluebikes"], lw=2,
                                   hatch="///"))
            ax.text(3, 7.0, "Night 00–06", ha="center", fontsize=16, color=MUTED,
                    bbox=dict(fc="white", ec="none", pad=2))
            ax.text(3, 4.4, "Vans idle", ha="center", va="center", fontsize=24, fontweight="bold",
                    bbox=dict(fc="white", ec="none", pad=4))
            ax.text(3, 2.6, "0–2 van moves seen\n01:00–05:00 in two weeks", ha="center", va="center",
                    fontsize=14, color=MUTED, bbox=dict(fc="white", ec="none", pad=3))
        save(fig, f"s02_problem_{step}.png")


# ---------------------------------------------------------------- slide 4: morning rush, 3 policies (full objective)
def morning():
    m = test("main_table.csv")
    order = [("bluebikes", "Bluebikes today\n(no night moves)", "bluebikes"),
             ("greedy", "Simple rule\n(fill/empty top 50)", "greedy"),
             ("slp", "Our stochastic LP", "stochastic")]
    bb = m.loc["bluebikes", "cost"]
    fails = m.failed_pickups + m.failed_returns
    saved = (fails["bluebikes"] - fails["slp"]) / 7
    NUM["morning"] = m.loc[[p for p, *_ in order], ["failure_cost", "bikes_moved", "cost"]].assign(
        vs_bb=lambda d: d.cost / bb - 1, failures=fails, failures_vs_bb=fails / fails["bluebikes"] - 1)
    NUM["morning_failed_rides_saved_per_morning"] = saved
    for step in (1, 2, 3):
        fig = plt.figure(figsize=(W, H))
        ax = fig.add_axes([0.03, 0.17, 0.62, 0.70])
        ax.set_xlim(-0.6, 2.6), ax.set_ylim(0, bb * 1.18)
        ax.set_yticks([])
        ax.set_xticks(range(3), [o[1] for o in order], fontsize=17)
        ax.tick_params(length=0)
        for i, (p, _, fam) in enumerate(order[:step]):
            v = m.loc[p, "cost"]
            ax.bar(i, v, width=0.62, color=FAM[fam])
            ax.text(i, v + bb * 0.02, fmt(v), ha="center", va="bottom", fontsize=17, color=MUTED)
            if p != "bluebikes":
                ax.text(i, v / 2, pct(v / bb - 1), ha="center", va="center", fontsize=34, fontweight="bold",
                        color="white" if p == "slp" else INK)
        fig.text(0.03, 0.95, "Morning cost, 06–10, 7 test mornings: 3 × no bike + 1 × no dock + $1 per bike moved",
                 fontsize=16, color=MUTED, va="top")
        if step == 3:
            fig.text(0.69, 0.62, f"≈{saved:.0f}", fontsize=54, fontweight="bold", color=FAM["stochastic"],
                     va="center")
            fig.text(0.69, 0.44, "fewer failed rides\nevery morning", fontsize=22, va="center")
            fig.text(0.69, 0.25, f"{pct(fails['slp'] / fails['bluebikes'] - 1)} of failed rides,\nsame 4 vans "
                     "moved to 00:00–06:00", fontsize=16, color=MUTED, va="center")
        save(fig, f"s04_morning_{step}.png")


# ---------------------------------------------------------------- slide 5: fleet size (full objective)
def fleet():
    s = pd.read_csv(R / "sweeps.csv")
    s = s[s.sweep == "vans"].pivot(index="value", columns="policy", values=["failure_cost", "bikes_moved"])
    full = s["failure_cost"] + s["bikes_moved"]          # 3 FP + FR + $1 per bike moved
    bb = test("main_table.csv").loc["bluebikes", "cost"]
    NUM["fleet_full"] = full.assign(ours_vs_bb=full.ours / bb - 1, greedy_vs_bb=full.greedy / bb - 1)
    x = full.index.to_numpy()
    for step in (1, 2):
        fig = plt.figure(figsize=(W, H))
        ax = fig.add_axes([0.05, 0.15, 0.70, 0.74])
        ax.set_xlim(1.3, 8.7), ax.set_ylim(6450, 7700)
        ax.set_yticks([])
        ax.set_xticks(x, [f"{int(v)} vans" for v in x], fontsize=17)
        ax.tick_params(length=0)
        ax.axhline(bb, color=FAM["bluebikes"], ls="--", lw=2)
        ax.text(1.35, bb + 30, f"Bluebikes today: {fmt(bb)}", fontsize=15, color=MUTED)
        ax.plot(x, full.greedy, "-o", color=FAM["greedy"], lw=4, ms=12)
        fig.text(0.77, 0.70, "Simple rule", fontsize=20, fontweight="bold", color="#b07800", va="center")
        fig.text(0.77, 0.585, "fill the 50 stations that lose\nthe most bikes, empty the 50\nthat gain the most", fontsize=14,
                 color=MUTED, va="center")
        g8 = full.greedy[8]
        ax.annotate(fmt(g8), (8, g8), xytext=(0, -34), textcoords="offset points", ha="center", fontsize=17,
                    fontweight="bold", color="#b07800")
        if step == 2:
            ax.plot(x, full.ours, "-o", color=FAM["robust"], lw=4, ms=12)
            o2 = full.ours[2]
            ax.annotate(fmt(o2), (2, o2), xytext=(0, -34), textcoords="offset points", ha="center", fontsize=17,
                        fontweight="bold", color=FAM["robust"])
            ax.annotate(fmt(full.ours[8]), (8, full.ours[8]), xytext=(0, -32), textcoords="offset points",
                        ha="center", fontsize=15, color=FAM["robust"])
            fig.text(0.77, 0.40, "Our robust LP", fontsize=20, fontweight="bold", color=FAM["robust"], va="center")
            fig.text(0.77, 0.30, "2 vans already beat\nthe rule with 8", fontsize=16, color=MUTED, va="center")
        fig.text(0.05, 0.95, "Morning cost, 06–10, 7 test mornings (failures + $1 per bike moved)  ·  lower is better",
                 fontsize=16, color=MUTED, va="top")
        save(fig, f"s05_fleet_{step}.png")


# ---------------------------------------------------------------- slide 7: decisions per day (same van hours)
def full_day():
    a = test("adp_table_final.csv").objective
    d = test("day_table_all_cases.csv").total_cost
    ref = a["dp2"]
    NUM["day"] = {"bluebikes": d["bluebikes"], "robust_lp_1step": d["lp_k1"], "slp_1step": d["slp"],
                  "twostage_stoch": d["twostage_t2+mid"], "twostage_ev": d["twostage_ev_t2+mid"],
                  **{f"adp{n}": a[f"dp{n}"] for n in (1, 2, 3, 4)},
                  **{f"adp{n}_vs_adp2": a[f"dp{n}"] / ref - 1 for n in (3, 4)},
                  "adp4_vs_robust_lp_1step": a["dp4"] / d["lp_k1"] - 1}
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0.05, 0.16, 0.76, 0.70])
    xs = np.array([2, 3, 4])
    ys = np.array([a[f"dp{n}"] for n in xs])
    ax.set_xlim(1.5, 4.9), ax.set_ylim(36500, 42800)
    ax.set_yticks([])
    ax.set_xticks(xs, ["2 decisions\nnight + 12:00", "3 decisions\nnight + 11:00, 15:00",
                       "4 decisions\nnight + 10, 13, 16:00"], fontsize=16)
    ax.tick_params(length=0)
    ax.plot(xs, ys, "-o", color=FAM["adaptive"], lw=4, ms=14)
    ax.annotate(fmt(ys[0]), (2, ys[0]), xytext=(0, 16), textcoords="offset points", ha="center", fontsize=17,
                color=FAM["adaptive"])
    ax.annotate(f"{fmt(ys[1])}   {ys[1] / ref - 1:+.1%}".replace("-", "−"), (3, ys[1]), xytext=(0, 18),
                textcoords="offset points", ha="left", fontsize=17, color=FAM["adaptive"])
    ax.annotate(f"{ys[2] / ref - 1:+.1%}".replace("-", "−"), (4, ys[2]), xytext=(18, 0),
                textcoords="offset points", ha="left", va="center", fontsize=40, fontweight="bold",
                color=FAM["adaptive"])
    ax.annotate(fmt(ys[2]), (4, ys[2]), xytext=(0, -26), textcoords="offset points", ha="center", va="top",
                fontsize=17, color=FAM["adaptive"])
    fig.text(0.05, 0.95, "Full-day cost, 06–24, 7 test days (failures + $1 per bike moved)  ·  lower is better",
             fontsize=16, color=MUTED, va="top")
    fig.text(0.05, 0.89, "Same 4 vans, same van hours (6 h night + 6 h day); only how often they re-plan changes",
             fontsize=15, color=MUTED, va="top")
    save(fig, "s07_full_day.png")


# ---------------------------------------------------------------- backup: morning failure cost (no moving cost)
def backup_failure_cost():
    m = test("main_table.csv")
    order = [("bluebikes", "Bluebikes today", "bluebikes"), ("greedy", "Simple rule", "greedy"),
             ("lp_k0", "Deterministic LP", "deterministic"), ("lp_k1", "Robust LP (k = 1)", "robust"),
             ("slp", "Stochastic LP", "stochastic"), ("hindsight", "Hindsight (perfect foresight)", "hindsight")]
    bb = m.loc["bluebikes", "failure_cost"]
    fig = plt.figure(figsize=(W, 5.0))
    ax = fig.add_axes([0.25, 0.08, 0.72, 0.80])
    y = np.arange(len(order))[::-1]
    for yi, (p, lab, fam) in zip(y, order):
        f = m.loc[p, "failure_cost"]
        ax.barh(yi, f, color=FAM[fam], height=0.62)
        ax.text(f + 80, yi, fmt(f) + ("" if p == "bluebikes" else f"   {pct(f / bb - 1)}"), va="center",
                fontsize=16, fontweight="bold" if p == "slp" else "normal")
    ax.set_yticks(y, [o[1] for o in order], fontsize=16)
    ax.tick_params(length=0)
    ax.set_xticks([])
    ax.set_xlim(0, bb * 1.25)
    fig.text(0.25, 0.97, "Failure cost only (3 × no bike + 1 × no dock, no moving cost), 06–10, 7 test mornings",
             fontsize=15, color=MUTED, va="top")
    NUM["backup_failure_cost"] = m.loc[[o[0] for o in order], ["failure_cost", "bikes_moved", "cost"]]
    save(fig, "b01_failure_cost.png")


# ---------------------------------------------------------------- backup: the formulation
def backup_formulation():
    fig = plt.figure(figsize=(W, 5.0))
    rows = [
        (0.92, r"$\min_{y,u,v,w}\ \ \sum_i \left(3\,u_i + 1\,v_i\right) + \frac{1}{2}\sum_i w_i$",
         "3 × failed pickups + failed returns + $1 per bike moved"),
        (0.76, r"$u_i \geq \hat d_i - y_i,\quad v_i \geq y_i - C_i - \hat d_i,\quad u_i, v_i \geq 0$",
         "shortage of bikes / of free docks"),
        (0.60, r"$w_i \geq |\,y_i - b_i\,|$", "bikes dropped or picked up at station i"),
        (0.44, r"$\sum_i y_i = \sum_i b_i,\qquad 0 \leq y_i \leq C_i$", "vans move bikes, they don't create them"),
    ]
    for yv, eq, note in rows:
        fig.text(0.02, yv, eq, fontsize=24, va="center")
        fig.text(0.56, yv, note, fontsize=15, color=MUTED, va="center")
    fig.text(0.02, 0.24, r"Stochastic LP: the failure terms become $G_i(y_i)$, the average failure cost over 245 past"
             r" mornings (convex, piecewise linear)", fontsize=15, va="center")
    fig.text(0.02, 0.12, r"$y_i$ = bikes at station $i$ at 06:00 (decision);  $b_i$ = bikes at 02:00;  "
             r"$C_i$ = docks;  $\hat d_i$ = forecast net outflow 06–10;  578 stations",
             fontsize=15, color=MUTED, va="center")
    save(fig, "b02_formulation.png")


if __name__ == "__main__":
    FIG.mkdir(parents=True, exist_ok=True)
    for f in (problem_timeline, morning, fleet, full_day, backup_failure_cost, backup_formulation):
        f()
    pd.set_option("display.width", 200, "display.max_columns", 30)
    for k, v in NUM.items():
        print(f"\n== {k}\n{v}")
