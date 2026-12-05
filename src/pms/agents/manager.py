"""Monitoring + rebalancing agent (one logical PM per account).

Daily it checks each account for: scheduled review, drift beyond band, passive limit
exceedances (market moves), holdings that became ineligible (profile change, ESG conversion,
expired suitability), cash below reserve and pending withdrawals. If anything triggers it
proposes orders: sells first (risk-reducing), then buys sized to the cash actually available.
It never writes to the ledger; it only proposes to the compliance gate.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..compliance.rules import portfolio_limit_violations
from ..config import SimConfig
from ..domain import ClientProfile, Order, Side, Universe
from .construction import build_target, eligible_mask
from .market_data import CleanSnapshot
from .research import ResearchView


@dataclass
class _Target:
    w: np.ndarray
    day: int
    version: int


class PortfolioManager:
    def __init__(self, universe: Universe, cfg: SimConfig) -> None:
        self.u, self.cfg = universe, cfg
        self.targets: dict[int, _Target] = {}
        self.trigger_counts: dict[str, int] = {}

    def _count(self, k: str) -> None:
        self.trigger_counts[k] = self.trigger_counts.get(k, 0) + 1

    def plan(self, day: int, p: ClientProfile, holdings: np.ndarray, cash: float,
             clean: CleanSnapshot, view: ResearchView, pending_withdrawal: float) -> list[Order]:
        u, cfg = self.u, self.cfg
        px = clean.price
        vals = holdings * px
        nav = cash + float(vals.sum())
        if nav <= 0:
            return []
        w = vals / nav
        t = self.targets.get(p.client_id)
        triggers = []
        if t is None or t.version != p.version or (day + p.client_id) % cfg.review_every == 0:
            t = _Target(build_target(p, u, cfg, view), day, p.version)
            self.targets[p.client_id] = t
            triggers.append("review")
        elig = eligible_mask(p, u, cfg)
        locked = np.array([tk in p.restricted_tickers for tk in u.tickers])
        bad_hold = (holdings > 0) & ~elig & ~locked
        if bad_hold.any():
            triggers.append("ineligible_holding")
        if portfolio_limit_violations(p, u, holdings, px, cash):
            triggers.append("limit_exceedance")
        if pending_withdrawal > 0:
            triggers.append("withdrawal")
        if np.max(np.abs(w - t.w)) > cfg.rebalance_band:
            triggers.append("drift")
        if triggers == ["review"] and np.max(np.abs(w - t.w)) <= cfg.rebalance_band / 2:
            return []
        if not triggers:
            return []
        for k in triggers:
            self._count(k)

        desired = t.w.copy()
        desired[locked] = w[locked]
        cash_need = pending_withdrawal / nav
        if cash_need > 0:
            free = desired[~locked].sum()
            if free > 0:
                desired[~locked] *= max(0.0, free - cash_need) / free
        delta = desired - w
        tradeable = clean.fresh & ~locked
        orders: list[Order] = []
        seq = 0

        def oid() -> str:
            nonlocal seq
            seq += 1
            return f"D{day:04d}-C{p.client_id:03d}-{seq:03d}"

        tol = cfg.price_tolerance * 0.75
        # Size each order so expected slippage stays inside the limit band (impact model inverse).
        spread = np.array(cfg.half_spread_bps)[u.tier - 1] / 1e4
        impact_room = np.clip((tol * 0.9 - spread) / cfg.impact_coef, 0.0, None) ** 2
        slice_ = np.minimum(u.adv * cfg.order_adv_slice, u.adv * impact_room).astype(np.int64)
        proceeds = 0.0
        for i in np.flatnonzero(tradeable & (holdings > 0)):
            force = bad_hold[i]
            if not force and delta[i] > -cfg.min_trade_weight:
                continue
            qty = int(holdings[i]) if force else min(int(holdings[i]), math.ceil(-delta[i] * nav / px[i]))
            qty = min(qty, int(slice_[i]))
            if qty <= 0:
                continue
            lim = px[i] * (1 - tol)
            proceeds += qty * lim * (1 - cfg.fee_bps / 1e4)
            orders.append(Order(oid(), p.client_id, int(i), Side.SELL, qty, lim, day, "pm", "rebalance"))

        if day >= p.kyc_expiry_day:      # KYC lapsed: risk-reducing sells only
            return orders
        # Gate is fail-closed (no buys while any limit is exceeded); don't propose doomed buys.
        h_after = holdings.astype(np.int64).copy()
        cash_after = cash + proceeds
        for o in orders:
            h_after[o.instrument] -= o.qty
        if portfolio_limit_violations(p, u, h_after, px, cash_after):
            self._count("buys_deferred_until_cured")
            return orders
        # Buys: budget = cash + worst-case sell proceeds - reserve - withdrawal, with fee/limit margin.
        reserve = p.min_cash * nav * 1.02
        budget = cash + proceeds - reserve - pending_withdrawal
        buys = [(i, delta[i]) for i in np.flatnonzero(tradeable & elig) if delta[i] > cfg.min_trade_weight]
        want = sum(d * nav for _, d in buys)
        scale = min(1.0, budget / want) if want > 0 else 0.0
        if scale <= 0:
            return orders
        margin = (1 + tol) * (1 + cfg.fee_bps / 1e4) + 1e-4
        for i, d in buys:
            lim = px[i] * (1 + tol)
            qty = min(int(d * nav * scale / (px[i] * margin)), int(slice_[i]))
            if qty > 0:
                orders.append(Order(oid(), p.client_id, int(i), Side.BUY, qty, lim, day, "pm", "rebalance"))
        return orders
