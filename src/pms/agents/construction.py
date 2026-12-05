"""Portfolio-construction agent: mandate-aware target weights.

1. Eligible set = instruments the client may buy today (mandate + suitability).
2. Sleeve weights: inverse-vol x (1 + 0.5 * signal) inside growth and defensive sleeves
   ("static" baseline: equal weight, no signal).
3. Growth fraction chosen by 1-D search so ex-ante portfolio vol ~ target_vol * risk_off
   (static baseline: fixed 70% of the growth cap).
4. Caps imposed by water-filling at `target_buffer` x each hard limit; unplaceable weight -> cash.

Construction tries to be compliant, but it is NOT trusted: the gate re-checks everything.
"""
from __future__ import annotations

import numpy as np

from ..config import SimConfig
from ..domain import ClientProfile, Universe
from .research import ResearchView


def eligible_mask(p: ClientProfile, u: Universe, cfg: SimConfig) -> np.ndarray:
    m = u.risk <= p.max_risk_rating
    m &= ~(u.is_complex & (not p.sophisticated))
    m &= ~((u.tier >= 3) & (p.horizon_years < cfg.min_horizon_illiquid))
    m &= u.esg >= p.min_esg
    m &= np.array([s not in p.excluded_sectors for s in u.sector])
    m &= np.array([t not in p.restricted_tickers for t in u.tickers])
    return m


def waterfill(base: np.ndarray, total: float, caps: np.ndarray, groups: np.ndarray,
              group_cap: float) -> np.ndarray:
    """Distribute `total` proportionally to `base` subject to per-name caps and per-group caps
    (groups < 0 are unconstrained). Weight that cannot be placed is left out (goes to cash)."""
    w = np.zeros_like(base)
    if total <= 0 or base.sum() <= 0:
        return w
    w = base / base.sum() * total
    frozen = base <= 0
    for _ in range(4 * len(base) + 10):
        excess = 0.0
        over = w > caps
        if over.any():
            excess += float((w[over] - caps[over]).sum())
            w[over] = caps[over]
        frozen |= w >= caps - 1e-12
        for g in np.unique(groups[groups >= 0]):
            m = groups == g
            s = float(w[m].sum())
            if s > group_cap + 1e-12:
                excess += s - group_cap
                w[m] *= group_cap / s
                frozen |= m
        if excess < 1e-12:
            break
        recv = ~frozen
        if not recv.any():
            break
        w[recv] += excess * base[recv] / base[recv].sum()
    return w


def build_target(p: ClientProfile, u: Universe, cfg: SimConfig, view: ResearchView) -> np.ndarray:
    elig = eligible_mask(p, u, cfg)
    adaptive = cfg.mode == "adaptive"
    if adaptive:
        base = (1.0 / view.vol) * (1.0 + 0.5 * view.signal)
    else:
        base = np.ones(u.n)
    base = np.where(elig, np.maximum(base, 0.0), 0.0)
    g_base = np.where(u.is_growth, base, 0.0)
    d_base = np.where(~u.is_growth, base, 0.0)
    b = cfg.target_buffer
    cash0 = min(1.0, p.min_cash / b + 0.01)
    invest = 1.0 - cash0
    a_max = min(p.max_growth * b, invest) if g_base.sum() > 0 else 0.0
    caps = np.where(u.is_sovereign, np.inf, p.max_position * b)

    def assemble(a: float) -> np.ndarray:
        wg = waterfill(g_base, a, caps, u.eq_sector_id, p.max_sector * b)
        wd = waterfill(d_base, invest - a, caps, -np.ones(u.n, dtype=int), 1.0)
        return wg + wd

    if adaptive:
        target_vol = p.target_vol * view.risk_off
        best, best_err = None, np.inf
        for a in np.linspace(0.0, a_max, 25):
            w = assemble(a)
            vol = float(np.sqrt(max(w @ view.cov @ w, 0.0)))
            err = abs(vol - target_vol)
            if err < best_err - 1e-12:
                best, best_err = w, err
        w = best
    else:
        w = assemble(0.7 * a_max)
    return w
