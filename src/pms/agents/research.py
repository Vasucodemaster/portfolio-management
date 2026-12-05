"""Research agent: online risk model and signals, shared by all portfolio managers.

* Covariance: EWMA (lambda=0.97) with 20% shrinkage to the diagonal, O(N^2) per day.
* Signal: 126-day momentum scaled by volatility, squashed to [-1, 1].
* Regime: short/long EWMA variance ratio of the growth basket -> risk-off multiplier in [0.5, 1].
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from .market_data import CleanSnapshot


@dataclass
class ResearchView:
    cov: np.ndarray        # annualised, shrunk
    vol: np.ndarray        # annualised
    signal: np.ndarray     # [-1, 1]
    risk_off: float        # multiplier on the risk budget


class ResearchAgent:
    MOM_WINDOW = 126

    def __init__(self, history: np.ndarray, growth_mask: np.ndarray, lam: float = 0.97, shrink: float = 0.2):
        lr = np.diff(np.log(history), axis=0)
        self.lam, self.shrink = lam, shrink
        self.cov = np.cov(lr[-126:].T)
        self.prev = history[-1].astype(float).copy()
        self.logp = deque(np.log(history[-(self.MOM_WINDOW + 1):]), maxlen=self.MOM_WINDOW + 1)
        self.growth = growth_mask
        idx = lr[:, growth_mask].mean(axis=1)
        self.var_s = float(idx[-21:].var())
        self.var_l = float(idx.var())

    def update(self, clean: CleanSnapshot) -> None:
        r = np.log(clean.price / self.prev)
        r[~clean.fresh] = 0.0
        self.prev = clean.price.copy()
        self.cov = self.lam * self.cov + (1 - self.lam) * np.outer(r, r)
        self.logp.append(np.log(clean.price))
        g = float(r[self.growth].mean())
        self.var_s = 0.90 * self.var_s + 0.10 * g * g
        self.var_l = 0.995 * self.var_l + 0.005 * g * g

    def view(self) -> ResearchView:
        d = np.diag(np.diag(self.cov))
        cov = ((1 - self.shrink) * self.cov + self.shrink * d) * 252
        vol = np.sqrt(np.maximum(np.diag(cov), 1e-10))
        mom = self.logp[-1] - self.logp[0]
        signal = np.tanh(mom / (vol * np.sqrt(len(self.logp) / 252) + 1e-9) / 2)
        ratio = np.sqrt(self.var_s / max(self.var_l, 1e-12))
        risk_off = float(np.clip(1.0 / max(ratio, 1e-9), 0.5, 1.0))
        return ResearchView(cov=cov, vol=vol, signal=signal, risk_off=risk_off)
