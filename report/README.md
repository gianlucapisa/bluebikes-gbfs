# Bluebikes van rebalancing: figures for the final report

Bluebikes riders fail in two ways: they find a station **empty** (failed pickup) or **full** (failed return).
We choose where vans move bikes, overnight and during the day, with several optimization models, and we
compare them on one shared score, the **full objective**:

> **3 × failed pickups + 1 × failed returns + $1 per bike moved** (lower is better)

Every comparison uses the **7 test days** (Nov 17–25, 2026). The 3 tuning days (Nov 12, 13, 16) were used only
to choose settings (k, τ, μ, scenario window). Failures are measured by replaying the real logged demand,
with Bluebikes' own van moves removed and hidden (censored) demand added back.

**The models in one line each**
- **Bluebikes**: what actually happened, with no night rebalancing.
- **Greedy**: a simple rule that fills the 50 stations with the largest forecast outflow and empties the 50 with
  the largest inflow.
- **Deterministic LP**: plans for the forecast as if it were certain.
- **Robust LP (k)**: plans for the bad end of an interval of ± k forecast standard deviations.
- **Robust SOCP (τ)**: like the robust LP, but only a budget τ of the stations can be wrong at the same time.
- **Stochastic LP**: plans for the average cost over 245 demand scenarios taken from past days.
- **2-step models**: plan the night shift and, at 12:00, a second shift with the same vans.
- **ADP**: decides 1–4 times a day, using an estimated value of each station's inventory for the rest of the day.

**Colours are the same in every chart:**
grey = Bluebikes · yellow = greedy · blue = deterministic · orange = robust · green = stochastic ·
purple = adaptive (ADP) · black = hindsight bound.
On the maps, green dots mean bikes dropped, red dots mean bikes picked up, and each van has its own line colour.

All figures are made by `model/charts.py` (`.venv/bin/python -m model.charts`) from the CSVs in `results/`.
No experiment is re-run. The only thing it recomputes is the van routes for Nov 17 (Figures 1–3), and those
reproduce the logged runs exactly.

| # | Figure | Question it answers |
|---|---|---|
| 1 | [Night routes, all vans](#1-the-winning-van-routes-on-one-night) | What does the best one-step plan do on a real night? |
| 2 | [One van up close](#2-one-van-up-close) | What does a single van actually do during its shift? |
| 3 | [ADP: night and noon](#3-the-adaptive-model-decides-twice) | How do the routes change when the vans decide twice a day? |
| 4 | [Morning comparison](#4-morning-rush-0610-policy-comparison) | Which policy fails least in the morning rush? |
| 5 | [Full-day ladder](#5-full-day-0624-the-method-ladder) | How much does each step up in method gain over a whole day? |
| 6 | [Decision epochs](#6-value-of-deciding-more-often) | Is it worth deciding more often during the day? |
| 7 | [Failures saved by protection](#7-failures-saved-by-protecting-against-uncertainty) | How many riders does protecting against uncertainty save, and at what cost in moves? |
| 8 | [Stress test](#8-robustness-under-forecast-error) | What happens when the forecast is worse than expected? |
| 9 | [Fleet size](#9-fleet-size) | What do extra vans buy? |
| 10 | [How much to protect](#10-how-much-to-protect) | How were k and τ chosen? |
| 11 | [Benders](#11-benders-convergence) | Can decomposition solve the two-stage model? |
| 12 | [VSS and EVPI](#12-value-of-the-stochastic-solution-and-of-perfect-information) | How much are scenarios worth, and how much is perfect foresight worth? |
| 13 | [Morning vs rest of day](#13-where-the-days-cost-comes-from) | When in the day do failures happen? |
| 14–15 | [Two van routes](#14-15-two-van-routes) | What does the routing heuristic output for single vans? |

---

## 1. The winning van routes on one night

![Stochastic LP night routes](figures/01_routes_slp_night.png)

**How to read it.** This is the night of Tue Nov 17 in Boston and Cambridge, with the stochastic LP (the best
one-step model). The 4 vans carry up to 20 bikes each and work 00:00–06:00. Each starts and ends at the depot
(star). Each line is one van's route, joining its stops in order. The vans really drive along streets; the
straight lines only show the order. Dot size is the number of bikes moved at that station.

**What it shows.** The vans move **198 bikes at 108 stations in 1,416 van-minutes**, out of 1,440 available, so
the fleet is almost fully used. They deliver 77% of the moves the LP asked for; the routing cannot reach
everything in 6 hours. Pick-ups and drop-offs are mixed in every area. Each van runs a chain of short
pick-up → drop-off trips nearby, not one long trip across the city. The numbers match `results/runs.csv`.

## 2. One van up close

![One van](figures/02_routes_one_van.png)

**How to read it.** The same plan, showing only van 1. The numbers on the map are the stop order and the arrows
give the direction. The right panel shows how many bikes are on the van after each stop through the night.
Red dots are pick-ups, green dots are drop-offs, and the dashed line is the van's 20-bike capacity.

**What it shows.** Van 1 makes **31 stops: 17 pick-ups and 14 drop-offs. It picks up 49 bikes and drops off all
49**, and it is back at the depot at 05:54. It spends about 3.4 h loading and unloading and the rest driving. The
load reaches the 20-bike capacity 6 times during the night. So capacity is a real limit: the van has to
empty before it can collect more. Most stops move only 1–4 bikes, plus a few big ones (15 picked up at stop 2,
11 dropped at stop 20). Moving a bike between two nearby stations costs little van time, and that is what the
plan exploits.

## 3. The adaptive model decides twice

![ADP two steps](figures/03_routes_adp_two_steps.png)

**How to read it.** The same day under the ADP model with 2 decisions. Left: the night shift (00:00–06:00).
Right: the same 4 vans re-plan at 12:00 from the inventory they actually find after the real morning, and work
12:00–18:00. Both maps cover the same area at the same scale, so you can compare where the vans go.

**What it shows.** The night shift moves **194 bikes at 110 stations**; the noon shift moves **203 bikes at 121
stations**. In total that is twice the van time of Figure 1, which is why the 2-step models can do better
(Figure 5). The noon plan is different from the night plan: it works on the imbalance the morning rush
actually created, not on a forecast made the night before. That is the value of deciding again. The numbers
match `results/adp_runs_final.csv`.

## 4. Morning rush (06–10): policy comparison

![Morning policy comparison](figures/04_morning_policies.png)

**How to read it.** One bar per policy. Each bar is the failure cost over the 7 test mornings: 3 × failed
pickups + failed returns, without the moving cost. Shorter is better. The dashed line is the hindsight bound:
the best night plan if we had known each morning's demand in advance.

**What it shows.** Compared with Bluebikes (7,485), the greedy rule saves 15%, the deterministic LP 26%, the
robust LP 32% and the **stochastic LP 35% (4,897)**. Each step from a simple rule to a model that accounts for
uncertainty saves more failures. Hindsight reaches 2,110 (−72%). The gap between 4,897 and 2,110 is the price
of not knowing the future. No forecast-based plan can close it; it is a ceiling, not a target.

## 5. Full day (06–24): the method ladder

![Full-day ladder](figures/05_full_day_ladder.png)

**How to read it.** The full objective (failures + moves) for the whole day, 06–24, summed over the 7 test days.
Methods go from simple (top) to the most adaptive (bottom). The % is the change against the 1-step robust LP
(43,245, dotted line). Hatched bars also use a daytime van shift with the same vans and crew (6 h), so they have
more van time than the plain, night-only bars. The axis starts at 36,000 so the differences are visible.

**What it shows.**
- With one night decision, the best is the stochastic LP (−0.4%).
- Re-deciding at noon helps much more: 2-step deterministic −2.7%, 2-step stochastic −3.7%.
- At 2 steps, planning over scenarios beats planning for the average day by about 1%.
- The ADP with 1, 2, 3 and 4 decisions a day gets −1.3%, −3.4%, −7.3% and **−9.1% (39,327)**.
- Bluebikes is +5.2%.

Over a full day, *when* you decide matters more than *how* you model uncertainty.

## 6. Value of deciding more often

![Decision epochs](figures/06_decision_epochs.png)

**How to read it.** The x-axis is the number of decisions per day: the night shift plus 0–3 daytime re-plans.
The y-axis is the full objective over the 7 test days. The purple line is the ADP. The other markers are the
1-step stochastic LP and the two 2-step models, for reference. All of 2–4 steps split the same 6 hours of
daytime van time; they only differ in how often the vans re-plan.

**What it shows.** ADP cost falls with every extra decision: 42,673 → 41,784 → 40,094 → 39,327. The gains are
largest going from 2 to 3 steps (−1,690). At 2 steps the exact 2-step stochastic model (41,642) is slightly
better than ADP (41,784, about 140). But ADP can add decision points cheaply, and with 3–4 steps it beats
every 2-step model by 1,500–2,300. Even the 1-step ADP beats the stochastic LP (42,673 vs 43,079), because it
values the night inventory for the whole day, not only for the morning.

## 7. Failures saved by protecting against uncertainty

![Failures saved by protection](figures/07_failures_saved_by_protection.png)

**How to read it. This chart counts failures, not the full objective.** A failure is one rider who couldn't
take or return a bike. They are counted once each, without the 3 : 1 weights and without the moving cost.
Each panel compares the protected models with the deterministic LP: failures avoided, extra bikes moved for that
protection, and the ratio of the two. The bottom-left panel shows the share of station-mornings with at least
one failure. Over the 7 test mornings, the deterministic LP leaves 3,116 failures and Bluebikes 4,087.

| Model | Failures avoided (7 mornings) | per morning | vs Bluebikes | Extra bikes moved | Failures avoided per extra bike |
|---|---|---|---|---|---|
| Robust LP k = 1 | 252 | 36 | 1,223 | +712 | 0.35 |
| Robust SOCP τ = 0.5 | 285 | 41 | 1,255 | +704 | 0.40 |
| Robust SOCP τ = 0.25 | 133 | 19 | 1,103 | +148 | 0.90 |
| **Stochastic LP** | **359** | **51** | **1,330** | +560 | 0.64 |

**What it shows.** The stochastic LP saves the most failures (51 per morning) and moves fewer extra bikes than
the robust LP. The SOCP with τ = 0.25 saves the most per extra bike, but the smallest total. The share of
station-mornings with a failure drops from 21.7% (deterministic) to 19.3–21.4%. An extra bike costs $1, and a
failure costs 1 (return) or 3 (pickup). So the robust LP's 0.35 failures per extra bike does not pay for
itself over the morning alone (Figure 10, left). It does over the full day (Figure 5).

## 8. Robustness under forecast error

![Stress test](figures/08_stress_forecast_error.png)

**How to read it.** Each night plan is replayed on the real test mornings, with extra random error added to
each station's demand: σ = 0 is the real morning, σ = 2 adds noise of twice the forecast's standard deviation.
There are 100 draws per day. Left: the average cost per morning (full objective, 06–10). Middle: CVaR95, the
average of the worst 5% of mornings. Right: each model's CVaR95 minus the deterministic LP's. A flat line there
means the two curves are parallel.

**What it shows.**
- Mean cost rises from about 910–970 per morning at σ = 0 to about 2,260–2,310 at σ = 2. CVaR95 rises from
  1,156–1,236 to 2,778–2,826.
- **The curves are nearly parallel: protection shifts the curve, it does not flatten it.** All models get hurt
  by a bad forecast in about the same way.
- On this morning-only objective, the robust LP and the SOCP sit *above* the deterministic LP at every σ,
  because they pay for more moves. The robust LP's CVaR95 gap is +80 at σ = 0 and +29 to +33 at σ ≥ 1.5. The
  SOCP (τ = 0.5) gap is +8 to +28.
- Only the stochastic LP crosses below the deterministic LP, from σ = 1 on (−7 to −16).

## 9. Fleet size

![Fleet size](figures/09_fleet_size.png)

**How to read it.** The failure cost over the 7 test mornings for 2, 4, 6 and 8 night vans: our robust LP
(orange) and the greedy rule (yellow). The % under each point is the change against Bluebikes (dashed line).

**What it shows.** Our model gets better with every van: 5,982 / 5,122 / 4,598 / 4,394 with 2 / 4 / 6 / 8 vans
(−20% / −32% / −39% / −41%). The gain per van shrinks, because the most useful moves are made first. Greedy
gets −12% with 2 vans, then stays at −15% to −16%. It only fills and empties a fixed list of 100 stations, so
its moves stay flat at 908–947 bikes and extra vans give it nothing more to do. With a good plan, 2 vans already beat greedy with 8. A smarter plan is worth more than a
bigger fleet.

## 10. How much to protect

![U-shapes](figures/10_how_much_protection.png)

**How to read it.**
- **Left:** the robust LP's interval width k, on the 7 test mornings. k = 0 is the deterministic LP. The solid
  line is the failure cost; the dashed line adds the $1 per bike moved.
- **Middle and right:** the robust SOCP's uncertainty budget τ (how many stations can be wrong at once), on the
  full-day objective. The middle panel is the tuning days, which were used to choose τ. The right panel is the
  test days, as a check. The blue dashed line is the deterministic LP. The dotted line marks the chosen τ = 0.5.

**What it shows.** Too little protection and too much both cost more: every curve is U-shaped.
- **k:** the failure cost is lowest at k = 1 (5,542 / **5,122** / 5,789 for k = 0 / 1 / 2). On the full morning
  objective, k = 0 is cheapest (6,474 vs 6,766), because k = 1 moves 712 more bikes. Over the full day, k = 1
  wins (Figure 5).
- **τ:** τ = 0.5 is the bottom of the U on the tuning days: 18,261, which is 529 below the deterministic LP,
  against 160–200 for τ = 0.1 and 0.25. The test days confirm it (43,232 vs 43,764). τ = 2 is worse than no
  protection on both sets of days, and τ = 1 on the test days.

## 11. Benders convergence

![Benders](figures/11_benders_convergence.png)

**How to read it.** Benders decomposition solves the two-stage model by alternating between a master problem
(the night plan) and the scenario subproblems. The **lower bound** (dashed) is what the master problem thinks is
achievable. The **upper bound** (solid) is the best plan actually found. When they meet, the plan is optimal.
This run is Nov 17 with 5 scenarios and 200 iterations per method (about 3 minutes each).

**What it shows.** Plain Benders (grey) closes the gap slowly: 21.9% after 10 iterations and 9.3% after 200.
In-out stabilisation (green) gets to 5.2% after 10 iterations and **2.7% after 200** (bounds 5,007–5,147).
Stabilisation clearly helps, but even so, Benders is too slow for the full model (578 first-stage variables).
The full-size runs solve the extensive form directly.

---

## Extra figures

### 12. Value of the stochastic solution and of perfect information

![VSS and EVPI](figures/12_vss_evpi.png)

**How to read it.** One column per test morning. Each marker is the expected cost of a plan over the 245
scenarios:
- **no night moves** (grey);
- **EEV** (blue): the plan made for the average day, scored on all scenarios;
- **RP** (green): the stochastic LP's plan;
- **WS** (black): perfect foresight, with a separate best plan for each scenario.

The gap EEV → RP is the value of the stochastic solution (VSS). The gap RP → WS is the expected value of
perfect information (EVPI).

**What it shows.** The stochastic plan beats the average-day plan on all 7 days: **VSS = 517 in total, 7.7%** of
EEV. Perfect foresight would save another **2,125, 34.2%** of RP. Most of the remaining cost comes from not
knowing the future, not from the model. These are in-sample numbers. PLAN §14.3 rounds them to 8% and 35%; the
35% is over all 10 days, and the 7 test days give 34.2%.

### 13. Where the day's cost comes from

![Morning vs rest of day](figures/13_morning_vs_rest_of_day.png)

**How to read it.** The full-day objective of each policy, split into failure cost 06–10 (solid), failure cost
10–24 (light) and the cost of bikes moved (hatched).

**What it shows.** **69–74% of the failure cost falls after 10:00**, for every policy. A night-only plan fixes
part of the morning but can do little about the evening. That is why the daytime re-planning in Figures 5–6
gives the biggest gains.

### 14–15. Two van routes

![Van 2](figures/14_route_van2.png) ![Van 3](figures/15_route_van3.png)

**How to read it.** Same night and plan as Figures 1–2 (Nov 17, stochastic LP), vans 2 and 3. Numbers are the stop
order; below each map, the bikes on board through the night.

**What it shows.** Van 2: **31 stops, 56 bikes picked up and 56 dropped, back at 05:57**. Van 3: **29 stops, 51 bikes,
back at 05:53**. Each reaches the 20-bike capacity once. Used in report Section 4.8 to show the routing output.

