"""Unit and property tests for data validation, construction, audit chain and verifier."""
import json

import numpy as np
import pytest

from pms.agents.construction import build_target, eligible_mask, waterfill
from pms.agents.market_data import MarketDataAgent
from pms.agents.research import ResearchAgent
from pms.audit import AuditLog, verify_chain
from pms.clients import generate_clients
from pms.config import SimConfig
from pms.compliance.rules import portfolio_limit_violations
from pms.market import MarketFeed, Snapshot, generate_market
from pms.verify import verify_run


def _hist(n=5, T=300, seed=0):
    rng = np.random.default_rng(seed)
    return 100 * np.exp(np.cumsum(rng.normal(0, 0.01, (T, n)), axis=0))


def test_market_data_rejects_nan_stale_and_spikes():
    h = _hist()
    mda = MarketDataAgent(h)
    p = h[-1] * 1.001
    p[0] = np.nan
    asof = np.array([1, 0, 1, 1, 1])      # instrument 1 is stale
    p[2] = h[-1, 2] * 3.0                  # fat-finger spike
    c = mda.ingest(Snapshot(1, p, asof))
    assert c.fresh.tolist() == [False, False, False, True, True]
    assert np.isfinite(c.price).all()
    assert c.price[2] == pytest.approx(h[-1, 2])


def test_market_data_confirms_genuine_large_move():
    h = _hist()
    mda = MarketDataAgent(h)
    new = h[-1].copy()
    new[0] *= 0.5                          # a real -50% gap that persists
    fresh = [mda.ingest(Snapshot(d, new * (1 + 0.001 * d), np.full(5, d))).fresh[0] for d in range(1, 5)]
    assert fresh == [False, False, True, True]


def test_waterfill_respects_caps_and_groups():
    rng = np.random.default_rng(3)
    for _ in range(200):
        n = 12
        base = rng.random(n) * (rng.random(n) > 0.2)
        caps = rng.uniform(0.02, 0.3, n)
        groups = rng.integers(-1, 3, n)
        gcap = rng.uniform(0.05, 0.5)
        total = rng.uniform(0.0, 1.0)
        w = waterfill(base, total, caps, groups, gcap)
        assert (w >= -1e-12).all() and (w <= caps + 1e-9).all()
        assert w.sum() <= total + 1e-9
        for g in range(3):
            assert w[groups == g].sum() <= gcap + 1e-9
        assert (w[base <= 0] == 0).all()


@pytest.mark.parametrize("seed", range(6))
def test_targets_are_eligible_and_inside_limits(seed):
    cfg = SimConfig(seed=seed)
    u, paths = generate_market(cfg, np.random.default_rng(seed))
    book = generate_clients(cfg, u, np.random.default_rng(seed + 100))
    view = ResearchAgent(paths.prices[: cfg.warmup_days + 1], u.is_growth).view()
    for mode in ("adaptive", "static"):
        for p in book.profiles:
            w = build_target(p, u, cfg.with_(mode=mode), view)
            assert (w >= 0).all() and w.sum() <= 1 - p.min_cash + 1e-9
            assert (w[~eligible_mask(p, u, cfg)] == 0).all()
            cash = 1.0 - w.sum()
            # target portfolio itself must satisfy every hard limit
            assert portfolio_limit_violations(p, u, w, np.ones(u.n), cash) == []


def test_universe_and_clients_are_seed_driven():
    cfg = SimConfig()
    u1, p1 = generate_market(cfg, np.random.default_rng(1))
    u2, p2 = generate_market(cfg, np.random.default_rng(2))
    assert not np.allclose(p1.prices, p2.prices)
    assert set(u1.risk.tolist()) >= {1, 2, 4, 5}
    book = generate_clients(cfg, u1, np.random.default_rng(1))
    assert len(book.profiles) == 50
    assert len({(p.risk_score, p.max_position, p.min_cash) for p in book.profiles}) > 30
    assert all(0 < p.min_cash < 0.2 for p in book.profiles)


def test_feed_fault_injection_is_reproducible():
    cfg = SimConfig(seed=3)
    _, paths = generate_market(cfg, np.random.default_rng(3))
    a = MarketFeed(paths, 0.1, np.random.default_rng(9))
    b = MarketFeed(paths, 0.1, np.random.default_rng(9))
    for d in range(20):
        sa, sb = a.snapshot(d), b.snapshot(d)
        assert np.array_equal(sa.price, sb.price, equal_nan=True)


def test_audit_chain_detects_edit_delete_reorder():
    log = AuditLog()
    for k in range(10):
        log.append("X", k, v=k)
    raw = log.raw()
    assert verify_chain(raw) == (True, -1)
    body, h = raw[4]
    edited = raw[:4] + [(body.replace('"v":4', '"v":5'), h)] + raw[5:]
    assert verify_chain(edited) == (False, 4)
    assert not verify_chain(raw[:3] + raw[4:])[0]
    assert not verify_chain([raw[1], raw[0]] + raw[2:])[0]
    # recomputing the hash of an edited entry still breaks the next back-link
    import hashlib
    nb = body.replace('"v":4', '"v":5')
    forged = raw[:4] + [(nb, hashlib.sha256(nb.encode()).hexdigest())] + raw[5:]
    assert verify_chain(forged) == (False, 5)


def test_verifier_is_not_vacuous():
    """Feed the independent auditor a log with a forbidden trade; it must flag it."""
    from tests.conftest import GateHarness
    h = GateHarness()
    i = h.idx(lambda x: x.is_complex)
    p = h.profile(sophisticated=False)
    h.open(p)
    order = {"id": "EVIL", "client": 0, "instrument": i, "side": 1, "qty": 10,
             "limit": float(h.price[i] * 1.01), "day": 0, "origin": "x", "reason": ""}
    px = float(h.price[i])
    h.audit.append("FILL", 0, order=order, price=px, fee=0.0, cash_delta=round(-10 * px, 2))
    prices = h.price[None, :]
    v = verify_run(h.audit.raw(), prices, np.ones_like(prices, dtype=bool), h.u, h.cfg)
    assert v["breaches"] >= 1
    assert any("complex" in b for b in v["breach_examples"])
    # and an edited log fails the chain check
    raw = h.audit.raw()
    raw[0] = (raw[0][0].replace('"cash":1000000.0', '"cash":9000000.0'), raw[0][1])
    assert not verify_run(raw, prices, np.ones_like(prices, dtype=bool), h.u, h.cfg)["chain_ok"]
