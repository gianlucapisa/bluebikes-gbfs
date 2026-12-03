"""Two-stage adaptive model: night shift (stage 1) + midday shift (stage 2), PLAN.md Phase 3b, D25.

Timeline: night vans set the 06:00 bikes y -> the morning 06-12 happens (scenario xi) -> at 12:00 a
midday shift moves bikes (at most M2) -> the evening 12-24 happens.

    min_y   lambda/2 sum_i |y_i - b_i|                                  night moves
          + alpha * max_{z in U(tau)} sum_i M_i(y_i, z_i)               morning worst case, budget set
          + (1/S) sum_xi Q(y, xi)                                       expected day, after adapting at noon
    s.t.    sum_i y_i = sum_i b_i,  0 <= y_i <= C_i,  1/2 sum_i |y_i - b_i| <= M1

Morning uncertainty (budget / CLT set, Bertsimas-Sim): d_i = mu_i + sigma_i z_i (06-12 net outflow),
    U(tau) = { z : |z_i| <= KBAR,  sum_i |z_i| <= Gamma },  Gamma = tau sqrt(n)
so not every station can be at its worst at once. M_i(y, z) = e max(0, d_i - y) + f max(0, y - C_i - d_i).
mu_i = forecast (06-10) + scenario mean of 10-12; sigma_i^2 = s_i^2 (October errors) + scenario variance of 10-12.
The worst case is an LP after duality: with t_i = |z_i| / KBAR,
    sum_i u0_i + (Gamma / KBAR) p + sum_i q_i,   p + q_i >= ud_i - u0_i,  p, q >= 0
    u0_i >= M_i(y, 0) pieces,  ud_i >= M_i(y, +-KBAR) pieces
(convexity in z makes the linear interpolation in t an upper bound, exact at vertices).

Second stage Q(y, xi): hourly LP over 06-24 for scenario xi (past weekday from the trips, morning centred
on the forecast). Per station and hour: x_{h+1} = x_h + R_h - P_h + u_h - v_h, 0 <= x <= C, cost e u + f v;
at 12:00 the midday shift moves bikes: w = x_12 + a - r, sum a = sum r <= M2, cost lambda sum a.
The morning failures are charged inside Q too: otherwise the LP could choose free "failures" to game the
12:00 inventory. So the expected term is the whole day and the worst-case morning term is a risk premium
on top (alpha = 1). Hourly netting understates failures a little (an LP relaxation of the replay).

Solved two ways: the extensive form (one LP with all scenarios) and Benders / L-shaped (our own loop:
master in y + robust terms + theta_s, one subproblem per scenario, optimality cuts from the duals of
x_0 = y; Q is always feasible, so no feasibility cuts).

Usage (from the repo root):
    python -m model.twostage --date 2026-11-17            # extensive form vs Benders on one night
"""
import argparse
import time
from datetime import date

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import linprog

from model import config
from model import scenarios as sc

H = config.DAY[1] - config.DAY[0]              # 18 hours, 06-24
H_MID = config.MIDDAY - config.DAY[0]          # 6: the move happens at the start of hour 6 (12:00)
H_FC = config.MORNING[1] - config.MORNING[0]   # 4: hours covered by the forecast (06-10)
KBAR = 3.0                                     # cap per station, in sigmas
TAU = 2.0                                      # Gamma = tau sqrt(n); chosen on the tuning days from {1, 2, 3}
M1 = 240                                       # night budget (12-02): the plan only asks what 4 vans can move in 6 h
M2 = 240                                       # midday budget = what 4 vans move in a 6 h shift (night average 235, 12-02)
ALPHA = 1.0
N_SCEN = 40                                    # scenarios in the two-stage LP (random sample of all past weekdays)
SEED = config.SEED
DAY_WEEKS = 8                                  # full-day scenarios: last 8 weeks of trips (chosen on tuning 12-02; None = all weekdays)


def load_day(weeks: int | None = None) -> dict:
    """Full-day 5-minute scenarios, optionally only the last `weeks` weeks of trips."""
    from datetime import timedelta
    weeks = DAY_WEEKS if weeks is None else weeks
    z = sc.load(day=True)
    if not weeks:
        return z
    end = max(z["dates"])
    return sc.load(start=end - timedelta(weeks=weeks) + timedelta(days=1), end=end, day=True)


# ------------------------------------------------------------------ data
def day_scenarios(inst: pd.DataFrame, n: int = N_SCEN, seed: int = SEED) -> dict:
    """Hourly P, R (S, N, 18) for a random sample of past weekdays, rows = inst.index; the 06-10 part is
    shifted (evenly per hour) so its mean net outflow equals the forecast f, as in the stochastic LP."""
    z = load_day()
    pick = np.sort(np.random.default_rng(seed).choice(len(z["dates"]), size=min(n, len(z["dates"])), replace=False))
    pos = z["ids"].get_indexer(inst.index)
    per_h = 60 // config.STEP_MIN

    def hourly(a):
        a = a[pick][:, np.maximum(pos, 0), :] * (pos >= 0)[None, :, None]
        return a.reshape(a.shape[0], a.shape[1], H, per_h).sum(axis=3).astype(float)

    P, R = hourly(z["P"]), hourly(z["R"])
    net_fc = (P - R)[:, :, :H_FC].sum(axis=2).mean(axis=0)                 # scenario mean 06-10 net outflow
    shift = (inst.f.to_numpy() - net_fc) / H_FC                             # + more pickups if forecast higher
    P[:, :, :H_FC] += np.maximum(shift, 0)[None, :, None]
    R[:, :, :H_FC] += np.maximum(-shift, 0)[None, :, None]
    return {"P": P, "R": R, "dates": z["dates"][pick]}


def morning_moments(inst: pd.DataFrame, scen: dict) -> tuple[np.ndarray, np.ndarray]:
    """mu, sigma of the 06-12 net outflow per station (forecast 06-10 + scenarios 10-12)."""
    late = (scen["P"] - scen["R"])[:, :, H_FC:H_MID].sum(axis=2)
    mu = inst.f.to_numpy() + late.mean(axis=0)
    sigma = np.sqrt(inst.s.to_numpy() ** 2 + late.var(axis=0))
    return mu, sigma


# ------------------------------------------------------------------ second stage
class Block:
    """Sparse LP of Q(y, xi) for one scenario. Variables: x (N, H+1), w (N), u (N, H), v (N, H), a (N), r (N)."""

    def __init__(self, P, R, C, e=config.E_FAILED_PICKUP, cost_f=config.F_FAILED_RETURN,
                 lam=config.LAMBDA_PER_BIKE, M2=M2):
        N = len(C)
        self.N = N
        nx, nw, nu = N * (H + 1), N, N * H
        self.off = {"x": 0, "w": nx, "u": nx + nw, "v": nx + nw + nu, "a": nx + nw + 2 * nu, "r": nx + nw + 2 * nu + N}
        self.n = nx + nw + 2 * nu + 2 * N
        X = lambda i, h: self.off["x"] + i * (H + 1) + h
        idx = np.arange(N)
        rows, cols, vals, rhs = [], [], [], []
        r0 = 0
        # (E0) x_{i,0} = y_i                                         rows 0..N-1
        rows += list(idx); cols += list(X(idx, 0)); vals += [1.0] * N; rhs += [0.0] * N
        r0 += N
        # (Ebal) x_{i,h+1} - pre_{i,h} - u_{i,h} + v_{i,h} = R - P
        for h in range(H):
            rr = r0 + idx
            pre = self.off["w"] + idx if h == H_MID else X(idx, h)
            uu = self.off["u"] + idx * H + h
            vv = self.off["v"] + idx * H + h
            rows += list(rr) * 4
            cols += list(X(idx, h + 1)) + list(pre) + list(uu) + list(vv)
            vals += [1.0] * N + [-1.0] * N + [-1.0] * N + [1.0] * N
            rhs += list(R[:, h] - P[:, h])
            r0 += N
        # (Emid) w - x_{6} - a + r = 0
        rr = r0 + idx
        rows += list(rr) * 4
        cols += list(self.off["w"] + idx) + list(X(idx, H_MID)) + list(self.off["a"] + idx) + list(self.off["r"] + idx)
        vals += [1.0] * N + [-1.0] * N + [-1.0] * N + [1.0] * N
        rhs += [0.0] * N
        r0 += N
        # (Ecount) sum a - sum r = 0
        rows += [r0] * (2 * N); cols += list(self.off["a"] + idx) + list(self.off["r"] + idx)
        vals += [1.0] * N + [-1.0] * N; rhs += [0.0]
        r0 += 1
        self.A_eq = sparse.csr_matrix((vals, (rows, cols)), shape=(r0, self.n))
        self.b_eq = np.array(rhs, float)
        self.A_ub = sparse.csr_matrix((np.ones(N), (np.zeros(N, int), self.off["a"] + idx)), shape=(1, self.n))
        self.b_ub = np.array([float(M2)])
        c = np.zeros(self.n)
        c[self.off["u"]:self.off["u"] + N * H] = e
        c[self.off["v"]:self.off["v"] + N * H] = cost_f
        c[self.off["a"]:self.off["a"] + N] = lam
        self.c = c
        ub = np.full(self.n, np.inf)
        ub[self.off["x"]:self.off["x"] + nx] = np.repeat(C, H + 1)
        ub[self.off["w"]:self.off["w"] + N] = C
        self.bounds = np.column_stack([np.zeros(self.n), ub])

    def solve(self, y: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
        """Q(y) and its subgradient (duals of x_0 = y)."""
        b = self.b_eq.copy()
        b[:self.N] = y
        res = linprog(self.c, A_ub=self.A_ub, b_ub=self.b_ub, A_eq=self.A_eq, b_eq=b, bounds=self.bounds, method="highs")
        if res.status != 0:
            raise RuntimeError(f"subproblem failed: {res.message}")
        return res.fun, res.eqlin.marginals[:self.N], res.x

    def parts(self, x: np.ndarray) -> dict:
        N, o = self.N, self.off
        u, v = x[o["u"]:o["u"] + N * H].reshape(N, H), x[o["v"]:o["v"] + N * H].reshape(N, H)
        return {"FP_morning": u[:, :H_MID].sum(), "FR_morning": v[:, :H_MID].sum(),
                "FP_evening": u[:, H_MID:].sum(), "FR_evening": v[:, H_MID:].sum(),
                "midday_moved": x[o["a"]:o["a"] + N].sum()}


# ------------------------------------------------------------------ first stage (master) pieces
def master_lp(inst, mu, sigma, tau=TAU, S=0, e=config.E_FAILED_PICKUP, cost_f=config.F_FAILED_RETURN,
              lam=config.LAMBDA_PER_BIKE, alpha=ALPHA, kbar=KBAR, M1=M1):
    """Variables [y, wn, u0, ud, q (N each), p, theta (S)]. Returns c, A_ub, b_ub, A_eq, b_eq, bounds, n_master."""
    N = len(inst)
    b, C = inst.b.to_numpy(float), inst.C.to_numpy(float)
    gamma = tau * np.sqrt(N)
    Y, WN, U0, UD, Q = (k * N for k in range(5))
    P_, TH = 5 * N, 5 * N + 1
    n = 5 * N + 1 + S
    I = sparse.identity(N, format="csr")
    Z = sparse.csr_matrix((N, N))
    zc = lambda k: sparse.csr_matrix((N, k))
    def row(*blocks):                       # blocks for y, wn, u0, ud, q, then p column, theta columns
        return sparse.hstack(list(blocks) + [zc(1), zc(S)])
    A = [row(I, -I, Z, Z, Z), row(-I, -I, Z, Z, Z),                              # wn >= |y - b|
         row(-e * I, Z, -I, Z, Z), row(cost_f * I, Z, -I, Z, Z),                 # u0 >= M(y, 0)
         row(-e * I, Z, Z, -I, Z), row(cost_f * I, Z, Z, -I, Z),                 # ud >= M(y, +-kbar)
         sparse.hstack([Z, Z, -I, I, -I, sparse.csr_matrix(-np.ones((N, 1))), zc(S)])]   # ud - u0 - q - p <= 0
    rhs = [b, -b, -e * mu, cost_f * (C + mu), -e * (mu + kbar * sigma), cost_f * (C + mu - kbar * sigma), np.zeros(N)]
    if M1 is not None:                                                           # 1/2 sum wn <= M1
        A.append(sparse.hstack([sparse.csr_matrix((1, N)), sparse.csr_matrix(np.full((1, N), 0.5)),
                                sparse.csr_matrix((1, 3 * N + 1 + S))]))
        rhs.append(np.array([float(M1)]))
    A_ub, b_ub = sparse.vstack(A).tocsr(), np.concatenate(rhs)
    A_eq = sparse.hstack([sparse.csr_matrix(np.ones((1, N))), sparse.csr_matrix((1, n - N))]).tocsr()
    c = np.zeros(n)
    c[WN:WN + N] = lam / 2
    c[U0:U0 + N] = alpha
    c[Q:Q + N] = alpha
    c[P_] = alpha * gamma / kbar
    c[TH:] = 1.0 / max(S, 1)
    bounds = [(0, ci) for ci in C] + [(0, None)] * (4 * N + 1) + [(0, None)] * S
    return c, A_ub, b_ub, A_eq, np.array([b.sum()]), bounds, n


def first_stage_cost(c, x, N, S):
    return float(c[:5 * N + 1] @ x[:5 * N + 1])


# ------------------------------------------------------------------ solvers
def extensive(inst, scen, mu, sigma, tau=TAU, **kw) -> dict:
    """One LP: master variables (no theta) + one Block per scenario, x0^s = y."""
    t0 = time.time()
    N, S = len(inst), len(scen["P"])
    C = inst.C.to_numpy(float)
    c, A_ub, b_ub, A_eq, b_eq, bounds, n = master_lp(inst, mu, sigma, tau, S=0, **kw)
    blocks = [Block(scen["P"][s], scen["R"][s], C) for s in range(S)]
    nb = blocks[0].n
    cs = [c] + [bl.c / S for bl in blocks]
    # equalities: master sum y; each block's rows, with E0 rows x0 - y = 0
    eq = [sparse.hstack([A_eq, sparse.csr_matrix((1, S * nb))])]
    beq = [b_eq]
    ub = [sparse.hstack([A_ub, sparse.csr_matrix((A_ub.shape[0], S * nb))])]
    bub = [b_ub]
    for s, bl in enumerate(blocks):
        left = sparse.csr_matrix((bl.A_eq.shape[0], n))
        left = sparse.lil_matrix(left)
        left[np.arange(N), np.arange(N)] = -1.0                       # x0 - y = 0
        mid = [sparse.csr_matrix((bl.A_eq.shape[0], nb))] * S
        mid[s] = bl.A_eq
        eq.append(sparse.hstack([left.tocsr()] + mid))
        rhs = bl.b_eq.copy(); rhs[:N] = 0.0
        beq.append(rhs)
        mid_ub = [sparse.csr_matrix((1, nb))] * S
        mid_ub[s] = bl.A_ub
        ub.append(sparse.hstack([sparse.csr_matrix((1, n))] + mid_ub))
        bub.append(bl.b_ub)
    allb = list(bounds) + [tuple(r) for bl in blocks for r in bl.bounds]
    build = time.time() - t0
    res = linprog(np.concatenate(cs), A_ub=sparse.vstack(ub).tocsr(), b_ub=np.concatenate(bub),
                  A_eq=sparse.vstack(eq).tocsr(), b_eq=np.concatenate(beq), bounds=allb, method="highs")
    if res.status != 0:
        raise RuntimeError(f"extensive form failed: {res.message}")
    y = res.x[:N]
    return {"y": y, "objective": res.fun, "first_stage": first_stage_cost(c, res.x, N, 0),
            "secs": time.time() - t0, "build_secs": build, "vars": len(res.x)}


def benders(inst, scen, mu, sigma, tau=TAU, tol=1e-3, max_iter=200, verbose=False, stabilize=True, **kw) -> dict:
    """Multi-cut L-shaped method. Returns y, bounds history, time.

    stabilize=True: in-out cut generation (Ben-Ameur & Neto 2007). The subproblems are solved at
    y_q = a * y_master + (1 - a) * y_best instead of at the master's point. Cuts stay valid (subgradients at
    y_q), the master's value stays a lower bound, but the iterates stop jumping between corners.
    a starts at 0.5; when the upper bound stalls a -> 1 (plain Kelley), which guarantees convergence."""
    t0 = time.time()
    N, S = len(inst), len(scen["P"])
    C = inst.C.to_numpy(float)
    c, A_ub, b_ub, A_eq, b_eq, bounds, n = master_lp(inst, mu, sigma, tau, S=S, **kw)
    blocks = [Block(scen["P"][s], scen["R"][s], C) for s in range(S)]
    cuts_A, cuts_b = [], []
    y = inst.b.to_numpy(float)
    ub_best, y_best, hist = np.inf, y, []
    a_mix, stall = (0.5 if stabilize else 1.0), 0
    for it in range(1, max_iter + 1):
        Qs, grads = [], []
        for bl in blocks:
            q, g, _ = bl.solve(y)
            Qs.append(q); grads.append(g)
        # upper bound: first-stage cost at y (solve the master pieces with y fixed) + mean Q
        fs = _first_stage_at(y, c, A_ub, b_ub, bounds, N, S)
        ub = fs + np.mean(Qs)
        if ub < ub_best - 1e-9:
            ub_best, y_best, stall = ub, y.copy(), 0
        else:
            stall += 1
            if stabilize and stall >= 3:
                a_mix = min(1.0, a_mix + 0.25)
        # cuts: theta_s >= Q_s + g_s (y' - y)  ->  g_s y' - theta_s <= g_s y - Q_s
        for s in range(S):
            row = np.zeros(n); row[:N] = grads[s]; row[5 * N + 1 + s] = -1.0
            cuts_A.append(row); cuts_b.append(grads[s] @ y - Qs[s])
        A = sparse.vstack([A_ub, sparse.csr_matrix(np.array(cuts_A))]).tocsr()
        res = linprog(c, A_ub=A, b_ub=np.concatenate([b_ub, cuts_b]), A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")
        if res.status != 0:
            raise RuntimeError(f"master failed: {res.message}")
        lb = res.fun
        y = a_mix * res.x[:N] + (1 - a_mix) * y_best          # next query point (in-out)
        gap = (ub_best - lb) / max(abs(ub_best), 1e-9)
        hist.append({"iter": it, "lower": lb, "upper": ub_best, "gap": gap, "secs": time.time() - t0})
        if verbose:
            print(f"  iter {it:2d}  LB {lb:9.1f}  UB {ub_best:9.1f}  gap {gap:.2%}  {time.time() - t0:5.0f}s", flush=True)
        if gap < tol:
            break
    return {"y": y_best, "objective": ub_best, "history": pd.DataFrame(hist), "secs": time.time() - t0,
            "iterations": len(hist)}


def _first_stage_at(y, c, A_ub, b_ub, bounds, N, S):
    """Night moves + robust morning term at a fixed y (min over the auxiliary variables)."""
    b = np.array([bd[1] for bd in bounds[:N]])  # unused, keeps signature simple
    lo_hi = [(yi, yi) for yi in y] + list(bounds[N:])
    res = linprog(c * np.r_[np.ones(5 * N + 1), np.zeros(S)], A_ub=A_ub, b_ub=b_ub, bounds=lo_hi, method="highs")
    return float(res.fun)


def round_y(y, inst) -> np.ndarray:
    from model.lp import _round_keep_total
    return _round_keep_total(y, inst.b.to_numpy(float), inst.C.to_numpy(float)).astype(int)


def evaluate_y(y, inst, scen, mu, sigma, tau=TAU, **kw) -> dict:
    """Objective pieces of a first-stage decision y on the scenarios (for comparisons)."""
    N, S = len(inst), len(scen["P"])
    C = inst.C.to_numpy(float)
    c, A_ub, b_ub, _, _, bounds, n = master_lp(inst, mu, sigma, tau, S=S, **kw)
    fs = _first_stage_at(y, c, A_ub, b_ub, bounds, N, S)
    parts, Qs = [], []
    for s in range(S):
        bl = Block(scen["P"][s], scen["R"][s], C)
        q, _, x = bl.solve(y)
        Qs.append(q); parts.append(bl.parts(x))
    p = pd.DataFrame(parts).mean()
    return {"first_stage": fs, "expected_Q": float(np.mean(Qs)), "total": fs + float(np.mean(Qs)), **p.round(1).to_dict()}


if __name__ == "__main__":
    from model import lp
    from model.forecast import ols
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="2026-11-17")
    ap.add_argument("--n", type=int, default=N_SCEN)
    ap.add_argument("--tau", type=float, default=TAU)
    ap.add_argument("--skip-extensive", action="store_true")
    ap.add_argument("--max-iter", type=int, default=200)
    a = ap.parse_args()
    d = date.fromisoformat(a.date)
    inst = lp.instance(d, ols(d))
    scen = day_scenarios(inst, a.n)
    mu, sigma = morning_moments(inst, scen)
    print(f"{d}: {len(inst)} stations, {len(scen['P'])} scenarios, tau = {a.tau}, Gamma = {a.tau * np.sqrt(len(inst)):.1f}")
    for stab in (False, True):
        bd = benders(inst, scen, mu, sigma, a.tau, stabilize=stab, max_iter=a.max_iter)
        h = bd["history"].iloc[-1]
        print(f"Benders ({'in-out' if stab else 'plain'}): UB {bd['objective']:.1f}, LB {h.lower:.1f}, gap {h.gap:.2%}, "
              f"{bd['iterations']} iterations, {bd['secs']:.0f}s")
        bd["history"].assign(method="in-out" if stab else "plain").to_csv(
            config.RESULTS / f"benders_{'inout' if stab else 'plain'}_{d}_{len(scen['P'])}s.csv", index=False)
    if not a.skip_extensive:
        ef = extensive(inst, scen, mu, sigma, a.tau)
        print(f"Extensive form: objective {ef['objective']:.1f}, {ef['vars']:,} variables, {ef['secs']:.0f}s "
              f"(build {ef['build_secs']:.0f}s); |y_EF - y_B|_1 = {np.abs(ef['y'] - bd['y']).sum():.1f}")
