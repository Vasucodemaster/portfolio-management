"""Seeded generation of 50 heterogeneous client mandates and their lifecycle events."""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from .config import SimConfig
from .domain import ESG_SENSITIVE_SECTORS, AssetClass, ClientProfile, Universe

TARGET_VOL = (0.04, 0.07, 0.10, 0.13, 0.16)
MAX_GROWTH = (0.20, 0.40, 0.60, 0.80, 0.95)


def apply_risk_score(p: ClientProfile, score: int) -> ClientProfile:
    """Derived suitability fields follow mechanically from the risk score."""
    score = int(np.clip(score, 1, 5))
    return replace(p, risk_score=score, max_risk_rating=score,
                   target_vol=TARGET_VOL[score - 1], max_growth=MAX_GROWTH[score - 1],
                   sophisticated=p.sophisticated and score >= 4)


@dataclass(frozen=True)
class ClientEvent:
    day: int
    client_id: int
    kind: str           # DEPOSIT | WITHDRAWAL | RISK_CHANGE | INSIDER | ESG_CONVERSION | KYC_RENEWAL
    value: float = 0.0  # fraction of NAV for flows, new score for RISK_CHANGE
    ticker: str = ""


@dataclass
class ClientBook:
    profiles: list[ClientProfile]
    initial_cash: np.ndarray
    legacy_value: np.ndarray            # (n_clients, n_instruments) legacy transfer-in positions, currency
    events: list[ClientEvent]


def _day(rng: np.random.Generator, D: int, lo: float, hi: float) -> int:
    """Random event day in [lo*D, hi*D), robust to short horizons."""
    a = int(lo * D)
    return int(rng.integers(a, max(int(hi * D), a + 1)))


def generate_clients(cfg: SimConfig, universe: Universe, rng: np.random.Generator) -> ClientBook:
    n, D = cfg.n_clients, cfg.n_days
    equity_tickers = [x.ticker for x in universe.instruments if x.asset_class == AssetClass.EQUITY]
    profiles, events = [], []
    init_cash = np.zeros(n)
    legacy = np.zeros((n, universe.n))

    for c in range(n):
        esg_client = rng.random() < 0.35
        excluded = frozenset(rng.choice(ESG_SENSITIVE_SECTORS, size=int(rng.integers(1, 3)),
                                        replace=False).tolist()) if esg_client else frozenset()
        insider = frozenset([str(rng.choice(equity_tickers))]) if rng.random() < 0.2 else frozenset()
        base = ClientProfile(
            client_id=c, risk_score=3, max_risk_rating=3, target_vol=0.1,
            horizon_years=float(np.round(rng.uniform(1, 15), 1)),
            sophisticated=bool(rng.random() < 0.4),
            max_position=float(rng.choice([0.05, 0.08, 0.10, 0.15])),
            max_sector=float(rng.choice([0.20, 0.25, 0.30, 0.40])),
            max_growth=0.6, min_cash=float(np.round(rng.uniform(0.02, 0.10), 3)),
            excluded_sectors=excluded, min_esg=50.0 if esg_client else 0.0,
            restricted_tickers=insider,
            kyc_expiry_day=_day(rng, D, 0.12, 2.0),
        )
        p = apply_risk_score(base, int(rng.integers(1, 6)))
        profiles.append(p)

        nav = float(np.exp(rng.uniform(np.log(1e5), np.log(5e6))))
        # Legacy transfer-in portfolio: random, NOT necessarily suitable or within limits.
        legacy_frac = rng.uniform(0.0, 0.7)
        k = int(rng.integers(2, 7))
        cand = [i for i in range(universe.n) if universe.tickers[i] not in insider]
        picks = rng.choice(cand, size=k, replace=False)
        alloc = rng.dirichlet(np.ones(k)) * legacy_frac * nav
        init_cash[c] = nav * (1 - legacy_frac)
        legacy[c, picks] = alloc

        # Cash flows roughly quarterly, plus occasional large redemption.
        for d in range(_day(rng, D, 0.01, 0.12), D, int(rng.integers(50, 80))):
            if rng.random() < 0.5:
                events.append(ClientEvent(d, c, "DEPOSIT", float(rng.uniform(0.01, 0.10))))
            else:
                events.append(ClientEvent(d, c, "WITHDRAWAL", float(rng.uniform(0.01, 0.12))))
        if rng.random() < 0.15:
            events.append(ClientEvent(_day(rng, D, 0.04, 1.0), c, "WITHDRAWAL", float(rng.uniform(0.25, 0.40))))
        # Profile lifecycle.
        if rng.random() < 0.30:
            new = p.risk_score + int(rng.choice([-2, -1, 1]))
            events.append(ClientEvent(_day(rng, D, 0.12, 0.96), c, "RISK_CHANGE", float(np.clip(new, 1, 5))))
        if rng.random() < 0.15:
            events.append(ClientEvent(_day(rng, D, 0.06, 0.96), c, "INSIDER", ticker=str(rng.choice(equity_tickers))))
        if not esg_client and rng.random() < 0.10:
            events.append(ClientEvent(_day(rng, D, 0.06, 0.96), c, "ESG_CONVERSION"))
        if p.kyc_expiry_day < D:
            renew = p.kyc_expiry_day + int(rng.integers(-20, 45))
            if 0 <= renew < D:
                events.append(ClientEvent(renew, c, "KYC_RENEWAL"))

    events.sort(key=lambda e: (e.day, e.client_id, e.kind))
    return ClientBook(profiles=profiles, initial_cash=init_cash, legacy_value=legacy, events=events)


def apply_profile_event(p: ClientProfile, ev: ClientEvent) -> ClientProfile:
    if ev.kind == "RISK_CHANGE":
        p = apply_risk_score(p, int(ev.value))
    elif ev.kind == "INSIDER":
        p = replace(p, restricted_tickers=p.restricted_tickers | {ev.ticker})
    elif ev.kind == "ESG_CONVERSION":
        p = replace(p, excluded_sectors=frozenset(ESG_SENSITIVE_SECTORS[:2]), min_esg=50.0)
    elif ev.kind == "KYC_RENEWAL":
        p = replace(p, kyc_expiry_day=ev.day + 365)
    else:
        raise ValueError(ev.kind)
    return replace(p, version=p.version + 1)
