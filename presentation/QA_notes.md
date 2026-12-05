# Q&A study notes: Bluebikes final presentation

Deck: `presentation/bluebikes_final_presentation.pptx` (8 main slides + 6 backup slides).
Rebuild: `.venv/bin/python -m model.slide_charts` then `.venv/bin/python presentation/build_deck.py`.
Script: about 660 spoken words, roughly 4.7 min at 140 words a minute.

## Which backup slide answers which question

| Likely question | Go to |
|---|---|
| Your report says 35%; why does the slide say 15%? | B1 |
| What exactly is the model? | B2 |
| What do the vans actually do in one night? | B3 |
| Is the routing realistic? | B4 |
| Why does re-planning during the day help so much? | B5 |
| Where does the data come from? | B6 |

## Answers (A = answer, R = reason, N = next step if any)

**B1. The report says 35%; why does the slide say 15%?**
A: The 35% is the failure cost alone. The slides use the full score, which also charges $1 per bike moved: 6,389 against 7,485, which is −15% (simple rule −3%).
R: Bluebikes moves no bikes at night, so the moving cost counts only against our plans; including it is the fair comparison. In riders, failed rides drop by a third (4,087 → 2,757).
Extra: hindsight (perfect foresight) has a failure cost of 2,110 (−72%). EVPI = 34% of the stochastic cost, so most of the remaining cost comes from not knowing the future.

**B2. What do you optimize?**
A: The number of bikes at each station at 6 am. u and v are the failed pickups and returns, and w counts the bikes moved.
R: The max and absolute-value terms are linearized with extra variables, so it is an LP. The stochastic version replaces the forecast terms with a convex, piecewise-linear average cost over 245 past mornings, so it is still an LP and still a min-cost flow.

**B3. What do the vans do?**
A: On Nov 17: 198 bikes at 108 stations, using 1,416 of the 1,440 van-minutes.
R: Each van makes short pick-up then drop-off hops nearby, not one long trip across the city.

**B4. Is the routing realistic?**
A: Mostly. Every van returns before 6:00, and its load stays between 0 and 20.
R: It is a randomized heuristic (1,000 plans, keep the best), not exact routing. It delivers about 75% of the moves the stochastic LP asks for.
N: The fixed-charge MIP in our next-week plan addresses exactly this.

**B5. Why does re-planning help?**
A: The noon plan starts from the real inventory after the morning, not from last night's forecast.
R: About 70% (69–74%) of the day's failure cost falls after 10 am, which no night plan can reach.

## Likely questions with no slide

- **Why 3 : 1 weights?** A failed pickup loses a whole trip; a failed return costs a detour. The report says the results barely change for e/f in {2, 3, 5} or λ in {0.5, 1, 2}.
- **Why not robust optimization?** We tried it. The robust LP (k = 1) and the SOCP save more failures than the deterministic LP but move about 700 more bikes, so over the morning they don't pay for themselves (6,766 vs 6,474). The stochastic LP wins on both measures. Under stress tests all models get worse in parallel.
- **Why not Benders?** We implemented it. With in-out stabilisation it reaches a 2.7% gap after 200 iterations, which is too slow, so we solve the extensive form.
- **Why did fleet size use the robust LP?** That sweep was run with the robust LP (k = 1); the slide says so. We did not re-run it with the stochastic LP.
- **Where is the −9.1% from the report?** It compares 4 decisions with the night-only robust LP, which has no day shift, so it mixes extra van time with more re-planning. The slide shows the like-for-like comparison: 4 vs 2 decisions with the same van hours, −5.9%.
- **Is 7 days enough?** It is our main limit. Next, we re-test on the days logged after Nov 25.
- **How do you know Bluebikes' vans don't work at night?** Our 5-minute logs show 0–2 jumps of 8 or more bikes between 01:00 and 05:00 in two weeks.
- **What about hidden demand?** When a station is empty or full, we add the riders who usually try to use it at that hour (up to ×3). Without that correction there is a separate table: `results/main_table_no_censoring.csv`.

**Questions the material can't answer** (say: "that's outside what we tested; the first step would be ..."): real dollar savings for Bluebikes, crew and union constraints on night shifts, weekends, and e-bikes vs classic bikes.

## Every number on the slides

| Number | Meaning | Source | Status |
|---|---|---|---|
| ≈580 (243 + 341) | Failed pickups + returns per morning, Bluebikes replay | main_table.csv (4,086.8 / 7) | sourced |
| 0–2 van moves 01–05 | Van-sized jumps at night in two weeks | report §2 (station logs) | **not in results/*.csv** |
| 7,485 / 7,235 / 6,389 | Morning full objective: Bluebikes / rule / stochastic LP (slide 4) | main_table.csv, column cost | sourced |
| −3% / −15% | Full objective vs Bluebikes (slide 4) | main_table.csv | sourced |
| ≈190, −33% | Fewer failed rides per morning; share of failed rides (raw counts) | main_table.csv (1,329.8 / 7; 2,757 / 4,087) | computed by me |
| −15% / −26% / −32% / −35% / −72% | Failure cost without moving cost (backup B1, the report's 35%) | main_table.csv, column failure_cost | sourced |
| 6,966 / 7,297 | Robust LP with 2 vans / rule with 8, full objective (slide 5) | sweeps.csv (failure cost + bikes moved) | computed by me |
| 6,222.23; 0.06 / 1.8 / 4.7 s | Network-flow objective over the 7 test nights; mean time per night | netflow.csv (test rows) | computed by me (report table uses 10 nights) |
| 41,784 / 40,094 / 39,327 | ADP full day with 2 / 3 / 4 decisions, same van hours (slide 7) | adp_table_final.csv | sourced |
| −4.0% / −5.9% | 3 and 4 decisions vs 2 (slide 7) | adp_table_final.csv | computed by me |
| −9.1% | Report's figure: 4 decisions vs night-only robust LP (more van time too); notes only | adp_table_final.csv, day_table_all_cases.csv | sourced, not on slides |
| ~70% | Share of the day's failure cost after 10:00 | day_table_all_cases.csv (69–74%) | sourced |
| ~75% | Planned moves delivered, stochastic LP | main_table.csv share_delivered 0.752 | sourced |
| 198 / 108 / 1,416 | Nov 17 night plan | runs.csv | sourced |
| 194 / 203 | ADP night / noon bikes, Nov 17 | adp_runs_final.csv | sourced |
| 578 stations, 245 scenarios, 4.6 M trips | Setup | report | report only |
