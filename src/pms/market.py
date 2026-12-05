"""Regime-switching multi-factor market simulator and a fault-injecting data feed.

Everything is generated from the seed: instrument parameters, ratings, regimes and paths.
No instrument, client or price is hardcoded, so every seed is an out-of-sample world.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .config import SimConfig
from .domain import (AssetClass, EQUITY_SECTORS, ESG_SENSITIVE_SECTORS, SOVEREIGN,
                     Instrument, Universe)

REGIMES = ("calm", "normal", "stress", "crisis")
MKT_MU = np.array([0.14, 0.08, -0.15, -0.45]) / 252
MKT_VOL = np.array([0.10, 0.15, 0.28, 0.50]) / np.sqrt(252)
RATE_DRIFT = np.array([0.0, 0.0, -0.00012, -0.00035])   # daily yield change: flight to quality
JUMP_PROB = np.array([0.001, 0.002, 0.01, 0.03])
TRANSITION = np.array([
    [0.985, 0.013, 0.002, 0.000],
    [0.010, 0.980, 0.009, 0.001],
    [0.005, 0.030, 0.950, 0.015],
    [0.000, 0.020, 0.060, 0.920],
])
RATE_KAPPA = 0.02        # daily mean reversion of the yield deviation
RATE_VOL = 0.0005        # daily yield change vol (5bp)
SECTOR_VOL = 0.005       # daily sector factor vol in the normal regime


@dataclass
class MarketPaths:
    prices: np.ndarray        # (warmup + n_days + 1, n) true prices
    regimes: np.ndarray       # (warmup + n_days + 1,)
    warmup: int

    def true_price(self, day: int) -> np.ndarray:
        return self.prices[self.warmup + day]


def _rating(ann_vol: float, complex_: bool) -> int:
    if complex_:
        return 5
    for r, cut in enumerate((0.05, 0.10, 0.18, 0.30), start=1):
        if ann_vol < cut:
            return r
    return 5


def generate_market(cfg: SimConfig, rng: np.random.Generator) -> tuple[Universe, MarketPaths]:
    specs = []  # (ticker, class, sector, beta, sector_id, dur, credit, idio, carry, tier, complex, esg)
    n_sec = len(EQUITY_SECTORS)
    for k in range(cfg.n_equities):
        sector = EQUITY_SECTORS[k % n_sec]
        beta = rng.uniform(0.4, 0.9) if sector == "Utilities" else rng.uniform(0.6, 1.5)
        idio = rng.uniform(0.06, 0.25) / np.sqrt(252)
        tier = 1 if rng.random() < 0.65 else 2
        base_esg = 25.0 if sector in ESG_SENSITIVE_SECTORS[:2] else (45.0 if sector == "Consumer" else 62.0)
        esg = float(np.clip(base_esg + rng.normal(0, 12), 0, 100))
        specs.append((f"{sector[:3].upper()}{k:02d}", AssetClass.EQUITY, sector, beta, k % n_sec,
                      0.0, 0.0, idio, 0.0, tier, False, esg))
    for dur in sorted(rng.choice([2, 3, 5, 7, 10, 20], size=4, replace=False)):
        specs.append((f"GOV{dur}Y", AssetClass.BOND, SOVEREIGN, 0.0, -1, float(dur), 0.0,
                      0.0004, 0.035 / 252, 1, False, 70.0))
    for j in range(3):
        dur = float(rng.uniform(3, 8))
        specs.append((f"IGC{j}", AssetClass.BOND, "Credit", 0.05, -1, dur, 1.0,
                      0.0015, 0.045 / 252, 1, False, float(rng.uniform(45, 70))))
    for j in range(2):
        dur = float(rng.uniform(2, 5))
        specs.append((f"HYC{j}", AssetClass.BOND, "Credit", 0.25, -1, dur, 3.0,
                      0.004, 0.07 / 252, 3, False, float(rng.uniform(30, 55))))
    specs.append(("GOLD", AssetClass.ALTERNATIVE, "Commodities", -0.15, -1, 0.0, 0.0, 0.009, 0.0, 1, False, 50.0))
    specs.append(("REIT", AssetClass.ALTERNATIVE, "RealEstate", 0.9, -1, 5.0, 0.0, 0.008, 0.0, 2, False, 60.0))
    specs.append(("EMKT", AssetClass.ALTERNATIVE, "EmergingMkts", 1.3, -1, 0.0, 0.0, 0.012, 0.0, 3, False, 40.0))
    specs.append(("LEV2X", AssetClass.ALTERNATIVE, "Derivatives", 2.0, -1, 0.0, 0.0, 0.001, -0.01 / 252, 1, True, 50.0))

    n = len(specs)
    beta = np.array([s[3] for s in specs])
    sec_id = np.array([s[4] for s in specs])
    dur = np.array([s[5] for s in specs])
    cred = np.array([s[6] for s in specs])
    idio = np.array([s[7] for s in specs])
    carry = np.array([s[8] for s in specs])

    instruments = []
    adv_base = {1: 400_000, 2: 80_000, 3: 15_000}
    for i, s in enumerate(specs):
        ann = np.sqrt((beta[i] * 0.16) ** 2 + (SECTOR_VOL ** 2 * 252 if sec_id[i] >= 0 else 0)
                      + (dur[i] * RATE_VOL) ** 2 * 252 + (cred[i] * 0.0003) ** 2 * 252
                      + idio[i] ** 2 * 252)
        instruments.append(Instrument(
            idx=i, ticker=s[0], asset_class=s[1], sector=s[2], risk_rating=_rating(ann, s[10]),
            liquidity_tier=s[9], adv=int(adv_base[s[9]] * rng.uniform(0.7, 1.3)),
            is_complex=s[10], esg=round(s[11], 2)))
    universe = Universe(tuple(instruments))

    T = cfg.warmup_days + cfg.n_days + 1
    regimes = np.empty(T, dtype=np.int64)
    regimes[0] = 1
    u = rng.random(T)
    cum = np.cumsum(TRANSITION, axis=1)
    for t in range(1, T):
        regimes[t] = int(np.searchsorted(cum[regimes[t - 1]], u[t]))
    regimes = np.minimum(regimes, 3)

    vm = MKT_VOL[regimes] / MKT_VOL[1]
    mkt = rng.normal(MKT_MU[regimes], MKT_VOL[regimes])
    jumps = rng.random(T) < JUMP_PROB[regimes]
    mkt = mkt - jumps * rng.uniform(0.03, 0.08, T)
    sector_f = rng.normal(0, SECTOR_VOL, (T, n_sec)) * vm[:, None]
    # Yield level is mean-reverting (Vasicek-style), so flight-to-quality rallies give back later.
    shocks = rng.normal(RATE_DRIFT[regimes], RATE_VOL)
    y = np.empty(T)
    y[0] = 0.0
    for t in range(1, T):
        y[t] = y[t - 1] - RATE_KAPPA * y[t - 1] + shocks[t]
    dy = np.diff(y, prepend=0.0)
    dcs = -0.02 * mkt + rng.normal(0, 0.0003, T) * vm
    eps = rng.normal(0, 1, (T, n)) * idio[None, :] * np.sqrt(vm)[:, None]

    sec_contrib = np.where(sec_id[None, :] >= 0, sector_f[:, np.clip(sec_id, 0, None)], 0.0)
    rets = (carry[None, :] + beta[None, :] * mkt[:, None] + sec_contrib
            - dur[None, :] * dy[:, None] - cred[None, :] * dcs[:, None] + eps)
    rets[0] = 0.0
    rets = np.clip(rets, -0.9, 3.0)
    p0 = np.where(np.array([s[1] == AssetClass.BOND for s in specs]), 100.0, rng.uniform(20, 200, n))
    prices = p0[None, :] * np.exp(np.cumsum(np.log1p(rets), axis=0))
    return universe, MarketPaths(prices=prices, regimes=regimes, warmup=cfg.warmup_days)


@dataclass
class Snapshot:
    day: int
    price: np.ndarray   # observed (possibly faulty) prices
    asof: np.ndarray    # day each price was actually stamped


class MarketFeed:
    """Vendor feed. With fault_rate > 0 it emits stale, missing (NaN) and fat-finger spike prices."""

    def __init__(self, paths: MarketPaths, fault_rate: float, rng: np.random.Generator):
        self.paths = paths
        self.fault_rate = fault_rate
        self.rng = rng
        n = paths.prices.shape[1]
        self._last_price = paths.prices[paths.warmup].copy()
        self._last_asof = np.zeros(n, dtype=np.int64) - 1
        self.faults_injected = {"stale": 0, "nan": 0, "spike": 0}

    def history(self) -> np.ndarray:
        return self.paths.prices[: self.paths.warmup + 1]

    def snapshot(self, day: int) -> Snapshot:
        true = self.paths.true_price(day).copy()
        n = true.shape[0]
        price, asof = true, np.full(n, day, dtype=np.int64)
        if self.fault_rate > 0:
            hit = self.rng.random(n) < self.fault_rate
            kind = self.rng.integers(0, 3, n)
            for i in np.flatnonzero(hit):
                if kind[i] == 0:
                    price[i], asof[i] = self._last_price[i], self._last_asof[i]
                    self.faults_injected["stale"] += 1
                elif kind[i] == 1:
                    price[i] = np.nan
                    self.faults_injected["nan"] += 1
                else:
                    f = self.rng.uniform(1.5, 4.0)
                    price[i] = price[i] * f if self.rng.random() < 0.5 else price[i] / f
                    self.faults_injected["spike"] += 1
        ok = np.isfinite(price)
        self._last_price = np.where(ok, price, self._last_price)
        self._last_asof = np.where(ok, asof, self._last_asof)
        return Snapshot(day=day, price=price, asof=asof)
