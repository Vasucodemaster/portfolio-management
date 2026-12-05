"""Execution agent: fills approved orders against the TRUE market (not the vendor feed).

Fill price = true price x (1 +/- (half-spread[tier] + impact * sqrt(qty / ADV))).
If that is worse than the order's limit the order is not filled (no partials).
"""
from __future__ import annotations

import math

from ..config import SimConfig
from ..domain import Fill, Order, Side, Universe
from ..market import MarketPaths


class ExecutionAgent:
    def __init__(self, paths: MarketPaths, universe: Universe, cfg: SimConfig) -> None:
        self.paths, self.u, self.cfg = paths, universe, cfg

    def execute(self, order: Order) -> Fill | None:
        i = order.instrument
        p = float(self.paths.true_price(order.day)[i])
        slip = self.cfg.half_spread_bps[self.u.tier[i] - 1] / 1e4 + \
            self.cfg.impact_coef * math.sqrt(order.qty / self.u.adv[i])
        price = round(p * (1 + slip) if order.side == Side.BUY else p * (1 - slip), 6)
        if (order.side == Side.BUY and price > order.limit_price) or \
           (order.side == Side.SELL and price < order.limit_price):
            return None
        fee = round(order.qty * price * self.cfg.fee_bps / 1e4, 2)
        return Fill(order.order_id, order.client_id, i, order.side, order.qty, price, fee, order.day)
