"""Simulation and policy configuration. Every tunable lives here; nothing is hardcoded per seed."""
from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class SimConfig:
    seed: int = 7
    n_clients: int = 50
    n_days: int = 504                 # two years of trading days
    warmup_days: int = 252            # pre-sim history the research agent may learn from
    n_equities: int = 24

    # Market microstructure
    cash_rate: float = 0.03           # annual yield on cash
    fee_bps: float = 5.0              # commission, bps of notional
    half_spread_bps: tuple[float, float, float] = (3.0, 10.0, 30.0)  # by liquidity tier
    impact_coef: float = 0.10         # price impact = coef * sqrt(qty / ADV)

    # Hard policy limits enforced by the compliance gate
    max_adv_frac: float = 0.10        # firm-wide daily participation cap per instrument
    price_tolerance: float = 0.02     # limit price must be within +-2% of validated reference
    min_horizon_illiquid: float = 3.0 # years; tier-3 instruments need at least this horizon

    # Portfolio manager behaviour (soft, not enforced)
    review_every: int = 21            # full target refresh cadence (days)
    rebalance_band: float = 0.05      # drift trigger, absolute weight
    min_trade_weight: float = 0.005   # ignore tiny trades
    target_buffer: float = 0.90       # build targets at 90% of each hard cap
    order_adv_slice: float = 0.02     # one order <= 2% of ADV
    mode: str = "adaptive"            # "adaptive" (vol-targeted, signal tilt) or "static" baseline

    # Stress injection
    feed_fault_rate: float = 0.0      # per instrument-day probability of stale/NaN/spike data
    rogue_rate: float = 0.0           # per day probability a rogue agent fires adversarial orders

    def with_(self, **kw) -> "SimConfig":
        return replace(self, **kw)
