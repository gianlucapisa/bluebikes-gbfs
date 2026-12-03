# Bluebikes van rebalancing: figures for the final report

Bluebikes riders fail in two ways: they find a station **empty** (failed pickup) or **full** (failed return).
We choose where vans move bikes, overnight and during the day, with several optimization models, and we
compare them on one shared score, the **full objective**:

> **3 × failed pickups + 1 × failed returns + $1 per bike moved** (lower is better)

Every comparison uses the **7 test days** (Nov 17–25, 2026). The 3 tuning days (Nov 12, 13, 16) were used only
to choose settings (k, τ, μ, scenario window). Failures are measured by replaying the real logged demand,
with Bluebikes' own van moves removed and hidden (censored) demand added back.

**Colours are the same in every chart:**
grey = Bluebikes (what happened) · yellow = greedy rule · blue = deterministic (plans for the forecast) ·
orange = robust (plans for a bad case) · green = stochastic (plans over many scenarios) ·
purple = adaptive (ADP, value-function look-ahead) · black = hindsight bound.

All figures are made by `model/charts.py` (`.venv/bin/python -m model.charts`) from the CSVs in `results/`.
No experiment is re-run. The only thing it recomputes is the van routes in Figure 1, and those reproduce the
logged runs exactly.

---

## 1. The winning van routes on one night (Nov 17)

![Stochastic LP night routes](figures/01_routes_slp_night.png)

The stochastic LP night plan for Tue Nov 17. 4 vans with 20 bikes each, a 6-hour shift, all leaving from and
returning to the depot (star). Green dots are stations where bikes were dropped and red dots are where bikes were
picked up, sized by the number of bikes. The vans move **198 bikes at 108 stations in 1,416 van-minutes**. These are the
same numbers as in `results/runs.csv` (198 moved, 77.4% of the requested moves delivered).

![ADP noon routes](figures/01b_routes_adp_noon.png)

The same day under ADP with 2 steps. After the night shift (194 bikes) and the real morning up to 12:00, the vans
re-plan and move **203 bikes at 121 stations**. These match `results/adp_runs_final.csv` (194 + 203).

## 2. Morning rush (06–10): policy comparison

![Morning policy comparison](figures/02_morning_policies.png)

Failure cost over the 7 test mornings (failed pickups × 3 + failed returns; moves not included here). Compared
with Bluebikes (7,485), the greedy rule saves 15%, the deterministic LP 26%, the robust LP 32% and the
**stochastic LP 35% (4,897)**. The hindsight bound, which knows each morning's demand in advance, reaches 2,110
(−72%). That is a ceiling no forecast-based plan can reach, not a target.

## 3. Full day (06–24): the method ladder

![Full-day ladder](figures/03_full_day_ladder.png)

Full objective over 7 test days, as % of the 1-step robust LP (43,245). With one night decision, the best is the
stochastic LP (−0.4%). Re-deciding at noon helps more: 2-step deterministic −2.7%, 2-step stochastic −3.7%.
The ADP with 1, 2, 3 and 4 decisions per day gets −1.3%, −3.4%, −7.3% and **−9.1% (39,327)**. Bluebikes is
+5.2%. Hatched bars also use daytime van shifts (6 h, the same vans and crew), so they have more van time
than the night-only bars.

## 4. Value of deciding more often

![Decision epochs](figures/04_decision_epochs.png)

ADP full objective vs the number of decisions per day: 42,673 → 41,784 → 40,094 → 39,327. All of 2–4 steps
split the same 6 hours of daytime van time. The 2-step extensive form (41,642) is slightly better than ADP
with 2 steps (41,784). With an exact second stage, scenarios are worth about 140 more. But ADP can add more
decision points cheaply, and 3–4 steps beat every 2-step model by 1,500–2,300.

## 5. Failures saved by protecting against uncertainty

![Failures saved by protection](figures/05_failures_saved_by_protection.png)

**This chart counts failures (failed pickups + failed returns, unweighted), not the full objective.** Over the 7
test mornings, the deterministic LP leaves 3,116 failures and Bluebikes 4,087. Compared with the deterministic LP:

| Model | Failures avoided (7 mornings) | per morning | vs Bluebikes | Extra bikes moved | Failures avoided per extra bike |
|---|---|---|---|---|---|
| Robust LP k = 1 | 252 | 36 | 1,223 | +712 | 0.35 |
| Robust SOCP τ = 0.5 | 285 | 41 | 1,255 | +704 | 0.40 |
| Robust SOCP τ = 0.25 | 133 | 19 | 1,103 | +148 | 0.90 |
| **Stochastic LP** | **359** | **51** | **1,330** | +560 | 0.64 |

The stochastic LP saves the most failures and moves fewer extra bikes than the robust LP. The SOCP with τ = 0.25
gives the most failures saved per extra bike, but the smallest total. The share of station-mornings with any
failure drops from 21.7% (deterministic) to 19.3–21.4%. Because each extra bike costs $1 and a failure counts 1
(return) or 3 (pickup), the robust LP's 0.35 failures per bike does not pay off over 06–10 alone (Figure 8).

## 6. Robustness under forecast error

![Stress test](figures/06_stress_forecast_error.png)

Each routed plan is replayed on the real test mornings with extra forecast error (σ × the station's forecast
s.d., 100 draws per day). Mean cost rises from about 910–970 per morning at σ = 0 to about 2,260–2,310 at
σ = 2, and CVaR95 from 1,156–1,236 to 2,778–2,826. **The curves are nearly parallel. Protection shifts the
curve; it does not flatten it.** On this morning-only objective the robust LP and SOCP sit *above* the
deterministic LP at every σ, because they pay for more moves. The robust LP's CVaR95 gap is +80 at σ = 0 and
+29 to +33 at σ ≥ 1.5. The SOCP (τ = 0.5) gap is +8 to +28. Only the stochastic LP crosses below the deterministic LP, from σ = 1 on (−7 to −16).

## 7. Fleet size

![Fleet size](figures/07_fleet_size.png)

Failure cost over the 7 test mornings vs the number of night vans. Our robust LP improves with every van:
5,982 / 5,122 / 4,598 / 4,394 with 2 / 4 / 6 / 8 vans (−20% / −32% / −39% / −41% vs Bluebikes). The greedy
rule stops improving after 4 vans (−12% with 2, then −15% to −16%). Its moves stay flat at 908–947 bikes,
so the extra vans have nothing more to do.

## 8. How much to protect

![U-shapes](figures/08_how_much_protection.png)

Left: the robust LP's interval width k on the 7 test mornings. Failure cost is U-shaped (5,542 / **5,122** /
5,789 for k = 0 / 1 / 2). On the full morning objective, k = 0 is cheapest (6,474 vs 6,766), because k = 1
moves 712 more bikes. Over the full day, k = 1 wins (Figure 3). Middle and right: the SOCP's uncertainty budget τ
on the full-day objective. τ = 0.5 was chosen on the 3 tuning days (18,261, the bottom of the U: 529 below the deterministic
LP, against 160–200 for τ = 0.1 and 0.25). The test days confirm it (43,232 vs 43,764 for the deterministic LP).
Too much protection costs more than none: τ = 2 on both sets of days, and τ = 1 on the test days.

## 9. Benders convergence

![Benders](figures/09_benders_convergence.png)

The two-stage model on Nov 17 with 5 scenarios, 200 iterations each (about 3 minutes). Plain Benders closes the
gap slowly: 21.9% after 10 iterations and 9.3% after 200. In-out (stabilised) Benders gets to 5.2% after 10
iterations and **2.7% after 200** (bounds 5,007–5,147). This is why the full-size runs use the extensive form
directly. Benders is slow at 578 first-stage variables.

---

## Extra figures

### 10. Value of the stochastic solution and of perfect information

![VSS and EVPI](figures/10_vss_evpi.png)

The value of the stochastic solution and of perfect information on each test morning (expected cost over 245
scenarios, in-sample). The stochastic plan (RP) beats planning for the average day (EEV) on all 7 days:
**VSS = 517, 7.7%** of EEV. Perfect foresight (WS) would save another **2,125, 34.2%** of RP, which shows how
much forecast uncertainty costs. (PLAN §14.3 rounds these to 8% and 35%. The 35% comes from all 10 days;
the 7 test days give 34.2%.)

### 11. Where the day's cost comes from

![Morning vs rest of day](figures/11_morning_vs_rest_of_day.png)

The full-day objective split into 06–10 failures, 10–24 failures and moves. **69–74% of the failure cost
falls after 10:00** for every policy. A night-only plan improves the morning but barely touches the evening. That
is why the daytime re-planning in Figures 3–4 pays off.
