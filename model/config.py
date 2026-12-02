"""All model parameters in one place (PLAN.md Section 6 and Decisions D2, D6, D12-D18, D20).

Base-case values are module constants. Sensitivity sweeps change ONE of them at a time
around the base case (see SWEEPS). Other modules should import from here, never hard-code.
"""
from datetime import date
from pathlib import Path

# ---------------------------------------------------------------- paths
DATA = Path("data")
OUT = Path("out")
RESULTS = Path("results")
TZ = "America/New_York"

# ---------------------------------------------------------------- time windows (local hours, [start, end))
SHIFTS = [(0, 6)]          # D2/D3: list of van shifts; first version = one night shift
MORNING = (6, 10)          # D2: peak the shift protects
DAY = (6, 24)              # two-stage model: morning 06-12, midday shift at 12:00, evening 12-24
MIDDAY = 12                # hour of the second-stage (midday) rebalancing
MIDDAY_SHIFT_MIN = 360     # midday van shift 12-18: same vans, crew and hours as the night (12-02)
STEP_MIN = 5               # GBFS logging interval
INVENTORY_HOUR = 2         # b_i and C_i are read at 02:00 (Section 4)
OBS_HOUR = 6               # obs06_i, benchmark (i) (D16)

# ---------------------------------------------------------------- fleet (D6)
N_VANS = 4
VAN_CAPACITY = 20          # bikes per van
VAN_KMH = 20.0             # on road distance, incl. traffic
ROAD_FACTOR = 1.3          # road km = straight km x 1.3 until OSRM (D20)
DISTANCES = "osrm"          # routing distances: "straight" (x ROAD_FACTOR) or "osrm" (model/osrm.py)
STOP_MIN = 5.0             # fixed minutes per stop
PER_BIKE_MIN = 0.5         # minutes per bike loaded or unloaded

# ---------------------------------------------------------------- costs (D13), $
E_FAILED_PICKUP = 3.0      # e
F_FAILED_RETURN = 1.0      # f
LAMBDA_PER_BIKE = 1.0      # λ, per bike moved

# ---------------------------------------------------------------- robust LP (D12)
K_CANDIDATES = [1, 2]      # chosen on the tuning mornings
K = 1                      # Phase 1 default until tuning is done
M_BIKES = None             # no bike budget: best on the tuning days (11-29, results/m_calibration.csv); the 6 h shift caps the vans
SLP_WINDOW = "all"         # scenarios for the stochastic LP: last 8 / 16 weeks of trips, or "all" (chosen on tuning days)
SLP_CENTER = True          # centre each station's scenarios on the forecast f (same information as the robust LP)

# ---------------------------------------------------------------- data cleaning
VAN_MOVE_THRESHOLD = 8     # |Δ| >= 8 bikes in one 5-min step = van move, removed (D17)
CENSORING_CAP = 3.0        # max demand inflation factor (D9)
CENSORING = True           # use censoring-corrected trips in the forecast and hidden demand (Phase 3, model/censoring.py)
BASELINE_WEEKS = 8         # stand-in forecast: mean/std over the last 8 weeks of weekdays

# ---------------------------------------------------------------- routing (D15)
ROUTING_TRIES = 1000       # full fleet plans, keep the best
RANDOM_TOP_N = 3           # pick randomly among the N closest useful stations
SEED = 15057               # fixed so every run gives the same plans

# ---------------------------------------------------------------- greedy benchmark (D14)
GREEDY_TOP_N = 50          # fill top-50 outflow stations, empty top-50 inflow stations (D14, 11-29: was 10)

# ---------------------------------------------------------------- days (Section 5, D21)
# School terms, inclusive. Weekdays inside a term get school = 1.
SCHOOL_TERMS = [
    (date(2025, 9, 2), date(2025, 12, 19)),   # Fall 2025 (trips start Nov 1, 2025)
    (date(2026, 1, 20), date(2026, 5, 15)),   # Spring 2026
    (date(2026, 9, 2), date(2026, 12, 18)),   # Fall 2026
]
EXTRA_HOLIDAYS = [date(2025, 11, 28), date(2026, 11, 27)]   # day after Thanksgiving (not federal, but campuses and offices close)
TUNING_DAYS = [date(2026, 11, d) for d in (12, 13, 16)]   # Nov 14 is a Saturday, replaced by Nov 16 (11-27)
TEST_DAYS = [date(2026, 11, d) for d in (17, 18, 19, 20, 23, 24, 25, 30)] + \
            [date(2026, 12, d) for d in (1, 2, 3)]

# ---------------------------------------------------------------- sensitivity (Section 6)
SWEEPS = {
    "N_VANS": [2, 4, 6, 8],
    "E_OVER_F": [2, 3, 5],          # varies e with f fixed at 1
    "LAMBDA_PER_BIKE": [0.5, 1, 2],
    "K": [0, 1, 2],                 # k = 0 is a comparison line only
}
