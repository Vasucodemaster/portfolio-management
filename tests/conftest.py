import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pms.agents.market_data import CleanSnapshot  # noqa: E402
from pms.audit import AuditLog  # noqa: E402
from pms.clients import apply_risk_score  # noqa: E402
from pms.compliance.gate import ComplianceGate  # noqa: E402
from pms.config import SimConfig  # noqa: E402
from pms.domain import ClientProfile, Order, Side  # noqa: E402
from pms.market import generate_market  # noqa: E402
from pms.orchestrator import run_simulation  # noqa: E402
from pms.verify import verify_run  # noqa: E402


@pytest.fixture(scope="session")
def full_stress_run():
    """The full 50-account x 504-day horizon with faulty data and an active rogue agent."""
    cfg = SimConfig(seed=2024, feed_fault_rate=0.02, rogue_rate=0.5)
    res = run_simulation(cfg)
    v = verify_run(res.audit.raw(), res.clean_prices, res.fresh, res.universe, cfg, res.gate.ledger)
    return cfg, res, v


class GateHarness:
    """A single-day sandbox around a real gate, with full control over profile and prices."""

    def __init__(self, seed: int = 1, **cfg_kw):
        self.cfg = SimConfig(seed=seed, **cfg_kw)
        self.u, self.paths = generate_market(self.cfg, np.random.default_rng(seed))
        self.audit = AuditLog()
        self.gate = ComplianceGate(self.u, self.cfg, self.audit)
        self.gate.start_day(0)
        self.price = self.paths.true_price(0).copy()
        self.fresh = np.ones(self.u.n, dtype=bool)
        self._seq = 0

    def clean(self) -> CleanSnapshot:
        return CleanSnapshot(day=self.gate._day, price=self.price.copy(), fresh=self.fresh.copy(),
                             age=np.zeros(self.u.n, dtype=np.int64))

    def profile(self, cid=0, score=5, **kw) -> ClientProfile:
        base = ClientProfile(client_id=cid, risk_score=5, max_risk_rating=5, target_vol=0.16,
                             horizon_years=10.0, sophisticated=True, max_position=0.10, max_sector=0.25,
                             max_growth=0.95, min_cash=0.05)
        p = apply_risk_score(base, score)
        from dataclasses import replace
        return replace(p, **kw) if kw else p

    def open(self, profile: ClientProfile, cash=1_000_000.0, holdings=None):
        h = np.zeros(self.u.n, dtype=np.int64) if holdings is None else np.asarray(holdings, dtype=np.int64)
        self.gate.open_account(profile, cash, h)

    def order(self, i, side=Side.BUY, qty=10, cid=0, limit=None, oid=None):
        self._seq += 1
        if limit is None:
            limit = self.price[i] * (1.01 if side == Side.BUY else 0.99)
        return Order(oid or f"T{self._seq}", cid, int(i), side, qty, float(limit), self.gate._day, "test")

    def idx(self, pred) -> int:
        for x in self.u.instruments:
            if pred(x):
                return x.idx
        raise LookupError

    def execute(self, o: Order):
        from pms.agents.execution import ExecutionAgent
        return ExecutionAgent(self.paths, self.u, self.cfg).execute(o)

    def trade(self, o: Order):
        d = self.gate.pre_trade(o, self.clean())
        if not d.approved:
            return d
        f = self.execute(o)
        assert f is not None, "test order should be fillable"
        return self.gate.commit(o, f, self.clean())


@pytest.fixture
def harness():
    return GateHarness()
