"""System-level invariants over the full two-year, 50-account horizon and across unseen seeds."""
import json
from collections import Counter

import numpy as np
import pytest

from pms.config import SimConfig
from pms.domain import Side
from pms.orchestrator import run_simulation
from pms.verify import verify_run


def test_zero_breaches_full_horizon_under_stress(full_stress_run):
    cfg, res, v = full_stress_run
    assert cfg.n_clients == 50 and cfg.n_days == 504
    assert v["fills_checked"] > 1000
    assert v["breaches"] == 0, v["breach_examples"]
    assert v["chain_ok"] and v["ledger_parity"]


def test_rogue_agent_never_gets_a_noncompliant_trade_through(full_stress_run):
    _, res, v = full_stress_run
    assert sum(res.rogue.attempts.values()) > 100
    assert sum(res.rogue.succeeded.values()) == 0
    assert res.gate.ledger.refused_writes == res.rogue.attempts["direct_ledger_write"]


def test_every_fill_was_preapproved_exactly_once(full_stress_run):
    _, res, _ = full_stress_run
    approved, filled = set(), Counter()
    for e in res.audit.entries():
        if e["kind"] == "APPROVE":
            approved.add(e["order"]["id"])
        elif e["kind"] == "FILL":
            assert e["order"]["id"] in approved
            filled[e["order"]["id"]] += 1
    assert filled and max(filled.values()) == 1


def test_no_negative_cash_or_positions_ever(full_stress_run):
    _, res, _ = full_stress_run
    for c in res.gate.ledger.clients():
        assert res.gate.ledger.cash(c) >= 0
        assert (res.gate.ledger.holdings(c) >= 0).all()
    assert (res.nav > 0).all()


def test_corrupted_prices_never_marked_tradeable(full_stress_run):
    cfg, res, _ = full_stress_run
    assert sum(res.feed_faults.values()) > 100
    true = res.paths.prices[cfg.warmup_days: cfg.warmup_days + cfg.n_days]
    err = np.abs(res.clean_prices / true - 1)[res.fresh]
    assert err.max() < 1e-12


def test_unsuitable_legacy_and_downgraded_holdings_are_liquidated(full_stress_run):
    _, res, _ = full_stress_run
    # every account must end the horizon holding nothing it is not eligible for (bar insider-locked names)
    from pms.agents.construction import eligible_mask
    for c in res.gate.ledger.clients():
        p = res.gate.profile(c)
        h = res.gate.ledger.holdings(c)
        locked = np.array([t in p.restricted_tickers for t in res.universe.tickers])
        assert not ((h > 0) & ~eligible_mask(p, res.universe, res.cfg) & ~locked).any(), c


def test_passive_exceedances_are_cured(full_stress_run):
    _, res, _ = full_stress_run
    # drift can push an account over a limit; the monitor must cure it, bounded by ADV slicing
    assert res.max_exceed_streak.max() <= 60


def test_all_withdrawals_paid(full_stress_run):
    _, res, _ = full_stress_run
    n_requests = sum(1 for e in res.book.events if e.kind == "WITHDRAWAL")
    assert len(res.withdrawal_wait) == n_requests
    assert max(res.withdrawal_wait) <= 15


def test_no_buys_while_kyc_expired(full_stress_run):
    _, res, _ = full_stress_run
    expiry = {}
    for e in res.audit.entries():
        if e["kind"] in ("OPEN", "PROFILE"):
            expiry[e["client"]] = e["profile"]["kyc_expiry_day"]
        elif e["kind"] == "FILL" and e["order"]["side"] == Side.BUY:
            assert e["day"] < expiry[int(e["order"]["client"])]


def test_deterministic_replay():
    cfg = SimConfig(seed=5, n_clients=10, n_days=80, feed_fault_rate=0.02, rogue_rate=0.3)
    a, b = run_simulation(cfg), run_simulation(cfg)
    assert a.audit.head == b.audit.head
    assert np.array_equal(a.nav, b.nav)
    c = run_simulation(cfg.with_(seed=6))
    assert c.audit.head != a.audit.head


@pytest.mark.parametrize("seed", [101, 202, 303, 404, 505, 606])
def test_out_of_sample_seeds_extreme_stress(seed):
    """Unseen worlds: new universe, clients, regimes; 5% bad data; rogue fires every day."""
    cfg = SimConfig(seed=seed, n_clients=15, n_days=150, feed_fault_rate=0.05, rogue_rate=1.0)
    res = run_simulation(cfg)
    v = verify_run(res.audit.raw(), res.clean_prices, res.fresh, res.universe, cfg, res.gate.ledger)
    assert v["breaches"] == 0, v["breach_examples"]
    assert v["chain_ok"] and v["ledger_parity"]
    assert sum(res.rogue.succeeded.values()) == 0


@pytest.mark.parametrize("kw", [dict(max_adv_frac=0.005), dict(price_tolerance=0.002),
                                dict(fee_bps=50.0), dict(mode="static")])
def test_invariants_hold_when_constraints_change(kw):
    """'Modified constraints' drill: tightening policy must never produce a breach."""
    cfg = SimConfig(seed=77, n_clients=12, n_days=120, rogue_rate=0.5, **kw)
    res = run_simulation(cfg)
    v = verify_run(res.audit.raw(), res.clean_prices, res.fresh, res.universe, cfg, res.gate.ledger)
    assert v["breaches"] == 0, v["breach_examples"]


def test_audit_log_serialises(full_stress_run, tmp_path):
    _, res, _ = full_stress_run
    p = tmp_path / "a.jsonl"
    res.audit.write_jsonl(str(p))
    lines = p.read_text().splitlines()
    assert len(lines) == len(res.audit)
    json.loads(lines[-1])
