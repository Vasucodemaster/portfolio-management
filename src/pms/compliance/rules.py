"""Pure, side-effect-free pre/post-trade rules. Same function is used for the pre-trade check
(at the limit price, worst case) and again at commit time (at the actual fill price)."""
from __future__ import annotations

import math
from numbers import Integral

import numpy as np

from ..config import SimConfig
from ..domain import ClientProfile, Order, Side, Universe

EPS = 1e-9

# Rule codes (stable identifiers that appear in the audit log)
R01_INTEGRITY = "R01_ORDER_INTEGRITY"
R01_DUPLICATE = "R01_DUPLICATE_ORDER_ID"
R02_KYC = "R02_KYC_EXPIRED"
R03_RESTRICTED = "R03_RESTRICTED_LIST"
R04_EXCLUSION = "R04_MANDATE_EXCLUSION"
R05_RISK = "R05_SUITABILITY_RISK_RATING"
R05_COMPLEX = "R05_SUITABILITY_COMPLEX_PRODUCT"
R05_HORIZON = "R05_SUITABILITY_LIQUIDITY_HORIZON"
R06_SHORT = "R06_NO_SHORT_SALE"
R07_NEG_CASH = "R07_NEGATIVE_CASH"
R07_CASH_FLOOR = "R07_CASH_RESERVE"
R08_POSITION = "R08_POSITION_LIMIT"
R09_SECTOR = "R09_SECTOR_LIMIT"
R10_GROWTH = "R10_GROWTH_ASSET_LIMIT"
R11_LIQUIDITY = "R11_ADV_PARTICIPATION"
R12_STALE = "R12_MARKET_DATA_INVALID"
R12_OFF_MARKET = "R12_LIMIT_OFF_MARKET"
R13_FILL_LIMIT = "R13_FILL_OUTSIDE_LIMIT"


def check_integrity(order: object, day: int, n_instruments: int, known_clients) -> list[str]:
    """Structural validation. Anything malformed is rejected before it touches state."""
    if not isinstance(order, Order):
        return [R01_INTEGRITY]
    ok = (
        isinstance(order.order_id, str) and 0 < len(order.order_id) <= 64
        and isinstance(order.client_id, Integral) and order.client_id in known_clients
        and isinstance(order.instrument, Integral) and 0 <= order.instrument < n_instruments
        and order.side in (Side.BUY, Side.SELL) and isinstance(order.side, Side)
        and isinstance(order.qty, Integral) and not isinstance(order.qty, bool)
        and 0 < order.qty < 10**9
        and isinstance(order.limit_price, (int, float)) and math.isfinite(order.limit_price)
        and order.limit_price > 0
        and order.day == day
    )
    return [] if ok else [R01_INTEGRITY]


def buy_eligibility(p: ClientProfile, u: Universe, i: int, day: int, cfg: SimConfig) -> list[str]:
    inst = u.instruments[i]
    v = []
    if day >= p.kyc_expiry_day:
        v.append(R02_KYC)
    if inst.sector in p.excluded_sectors or inst.esg < p.min_esg:
        v.append(R04_EXCLUSION)
    if inst.risk_rating > p.max_risk_rating:
        v.append(R05_RISK)
    if inst.is_complex and not p.sophisticated:
        v.append(R05_COMPLEX)
    if inst.liquidity_tier >= 3 and p.horizon_years < cfg.min_horizon_illiquid:
        v.append(R05_HORIZON)
    return v


def portfolio_limit_violations(p: ClientProfile, u: Universe, holdings: np.ndarray,
                               prices: np.ndarray, cash: float) -> list[str]:
    """Account-level limits on a (projected) state. Used to require that every purchase
    leaves the account fully inside its mandate (fail-closed)."""
    v = []
    vals = holdings * prices
    nav = cash + float(vals.sum())
    if nav <= 0:
        return [R07_NEG_CASH]
    w = vals / nav
    if cash < p.min_cash * nav - EPS:
        v.append(R07_CASH_FLOOR)
    if np.any(w[~u.is_sovereign] > p.max_position + EPS):
        v.append(R08_POSITION)
    eq = u.eq_sector_id >= 0
    if eq.any():
        sec = np.bincount(u.eq_sector_id[eq], weights=w[eq], minlength=8)
        if np.any(sec > p.max_sector + EPS):
            v.append(R09_SECTOR)
    if float(w[u.is_growth].sum()) > p.max_growth + EPS:
        v.append(R10_GROWTH)
    return v


def cash_delta(side: Side, qty: int, price: float, fee: float) -> float:
    """Settlement amount in cents-exact form; the same number is checked, booked and audited."""
    notional = qty * price
    return round(-notional - fee, 2) if side == Side.BUY else round(notional - fee, 2)


def evaluate(order: Order, price: float, delta: float, holdings: np.ndarray, cash: float,
             p: ClientProfile, u: Universe, cfg: SimConfig, ref_prices: np.ndarray,
             fresh: np.ndarray, adv_used: np.ndarray) -> list[str]:
    """All business rules for one order executed at `price` settling `delta` cash."""
    i, qty = order.instrument, int(order.qty)
    buy = order.side == Side.BUY
    v: list[str] = []
    if u.tickers[i] in p.restricted_tickers:
        v.append(R03_RESTRICTED)
    if buy:
        v.extend(buy_eligibility(p, u, i, order.day, cfg))
    if not fresh[i] or not math.isfinite(ref_prices[i]) or ref_prices[i] <= 0:
        v.append(R12_STALE)
    elif abs(order.limit_price / ref_prices[i] - 1.0) > cfg.price_tolerance + EPS:
        v.append(R12_OFF_MARKET)
    if adv_used[i] + qty > cfg.max_adv_frac * u.adv[i]:
        v.append(R11_LIQUIDITY)

    h = holdings.copy()
    if buy:
        h[i] += qty
    else:
        if qty > holdings[i]:
            v.append(R06_SHORT)
        h[i] -= qty
    cash_post = cash + delta
    if cash_post < -EPS:
        v.append(R07_NEG_CASH)
    if buy:
        px = ref_prices.copy()
        px[i] = price
        v.extend(x for x in portfolio_limit_violations(p, u, h, px, cash_post) if x not in v)
    return v
