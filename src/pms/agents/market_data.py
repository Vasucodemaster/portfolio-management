"""Market-data agent: validates the vendor feed before anyone may trade on it.

A price is *fresh* only if it is finite, positive, stamped today, and not an implausible
jump versus the last validated price (fat-finger filter). Implausible jumps are quarantined
until confirmed by consecutive consistent prints. Valuation always uses the last validated price.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..market import Snapshot


@dataclass
class CleanSnapshot:
    day: int
    price: np.ndarray    # last validated price (always finite)
    fresh: np.ndarray    # bool: validated today -> tradeable
    age: np.ndarray      # days since last validated print


class MarketDataAgent:
    JUMP_FLOOR = 0.30        # |log return| band considered implausible without confirmation
    JUMP_CAP = 0.35          # circuit-breaker: never accept a >35% one-day print unconfirmed
    JUMP_SIGMAS = 10.0
    CONFIRM_DAYS = 3
    CONFIRM_TOL = 0.05

    def __init__(self, history: np.ndarray, lam: float = 0.94) -> None:
        self.last = history[-1].astype(float).copy()
        lr = np.diff(np.log(history), axis=0)
        self.ewvar = np.maximum(lr[-60:].var(axis=0), 1e-8)
        self.lam = lam
        n = self.last.shape[0]
        self.age = np.zeros(n, dtype=np.int64)
        self._pending = np.full(n, np.nan)
        self._pending_n = np.zeros(n, dtype=np.int64)
        self.rejections = {"nan": 0, "stale": 0, "jump": 0}

    def ingest(self, snap: Snapshot) -> CleanSnapshot:
        p = snap.price
        finite = np.isfinite(p) & (p > 0)
        stamped = snap.asof == snap.day
        self.rejections["nan"] += int((~finite).sum())
        self.rejections["stale"] += int((finite & ~stamped).sum())
        cand = finite & stamped
        lr = np.zeros_like(p)
        lr[cand] = np.log(p[cand] / self.last[cand])
        limit = np.clip(self.JUMP_SIGMAS * np.sqrt(self.ewvar), self.JUMP_FLOOR, self.JUMP_CAP)
        jump = cand & (np.abs(lr) > limit)
        # confirmation of a genuine large move: N consecutive consistent prints
        for i in np.flatnonzero(jump):
            if self._pending_n[i] > 0 and abs(p[i] / self._pending[i] - 1) < self.CONFIRM_TOL:
                self._pending_n[i] += 1
            else:
                self._pending[i], self._pending_n[i] = p[i], 1
            if self._pending_n[i] >= self.CONFIRM_DAYS:
                jump[i] = False
        self.rejections["jump"] += int(jump.sum())
        ok = cand & ~jump
        self._pending_n[ok] = 0
        self.ewvar[ok] = self.lam * self.ewvar[ok] + (1 - self.lam) * np.minimum(lr[ok] ** 2, 0.25)
        self.last[ok] = p[ok]
        self.age = np.where(ok, 0, self.age + 1)
        return CleanSnapshot(day=snap.day, price=self.last.copy(), fresh=ok, age=self.age.copy())
