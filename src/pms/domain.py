"""Core immutable domain types shared by all agents."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import IntEnum

import numpy as np


class AssetClass(IntEnum):
    EQUITY = 0
    BOND = 1
    ALTERNATIVE = 2


class Side(IntEnum):
    BUY = 1
    SELL = -1


EQUITY_SECTORS = (
    "Technology", "Financials", "Healthcare", "Energy",
    "Consumer", "Industrials", "Utilities", "Defense",
)
ESG_SENSITIVE_SECTORS = ("Energy", "Defense", "Consumer")
SOVEREIGN = "Sovereign"


@dataclass(frozen=True)
class Instrument:
    idx: int
    ticker: str
    asset_class: AssetClass
    sector: str
    risk_rating: int        # 1 (lowest) .. 5 (highest), derived from model volatility
    liquidity_tier: int     # 1 liquid .. 3 illiquid
    adv: int                # average daily volume, units
    is_complex: bool        # leveraged / derivative-like product
    esg: float              # 0..100


class Universe:
    """Instrument metadata plus vectorised views used on hot paths."""

    def __init__(self, instruments: tuple[Instrument, ...]):
        self.instruments = instruments
        self.n = len(instruments)
        self.by_ticker = {x.ticker: x.idx for x in instruments}
        self.tickers = [x.ticker for x in instruments]
        self.sector = [x.sector for x in instruments]
        self.asset_class = np.array([int(x.asset_class) for x in instruments])
        self.is_growth = self.asset_class != int(AssetClass.BOND)
        self.is_sovereign = np.array([x.sector == SOVEREIGN for x in instruments])
        self.risk = np.array([x.risk_rating for x in instruments])
        self.tier = np.array([x.liquidity_tier for x in instruments])
        self.adv = np.array([x.adv for x in instruments], dtype=np.int64)
        self.is_complex = np.array([x.is_complex for x in instruments])
        self.esg = np.array([x.esg for x in instruments])
        # equity sector id (0..7) for sector-limit aggregation, -1 for non-equities
        self.eq_sector_id = np.array([
            EQUITY_SECTORS.index(x.sector) if x.asset_class == AssetClass.EQUITY else -1
            for x in instruments
        ])


@dataclass(frozen=True)
class ClientProfile:
    client_id: int
    risk_score: int                 # 1 conservative .. 5 aggressive
    max_risk_rating: int            # highest instrument risk rating the client may buy
    target_vol: float               # annualised volatility objective
    horizon_years: float
    sophisticated: bool             # may buy complex products
    max_position: float             # per-instrument cap (non-sovereign), fraction of NAV
    max_sector: float               # per equity-sector cap
    max_growth: float               # equities + alternatives cap
    min_cash: float                 # liquidity reserve, fraction of NAV
    excluded_sectors: frozenset = field(default_factory=frozenset)
    min_esg: float = 0.0
    restricted_tickers: frozenset = field(default_factory=frozenset)   # insider list: no trading at all
    kyc_expiry_day: int = 10**9
    version: int = 0

    def to_json(self) -> dict:
        d = asdict(self)
        d["excluded_sectors"] = sorted(self.excluded_sectors)
        d["restricted_tickers"] = sorted(self.restricted_tickers)
        return d


@dataclass(frozen=True)
class Order:
    order_id: str
    client_id: int
    instrument: int
    side: Side
    qty: int
    limit_price: float
    day: int
    origin: str
    reason: str = ""

    def key(self) -> tuple:
        return (self.order_id, self.client_id, self.instrument, int(self.side),
                self.qty, float(self.limit_price), self.day)


@dataclass(frozen=True)
class Fill:
    order_id: str
    client_id: int
    instrument: int
    side: Side
    qty: int
    price: float
    fee: float
    day: int


@dataclass(frozen=True)
class Decision:
    approved: bool
    violations: tuple[str, ...] = ()
