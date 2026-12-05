"""Unit + adversarial tests of every rule in the compliance gate, one violation at a time."""
from dataclasses import replace

import numpy as np
import pytest

from pms.compliance import rules as R
from pms.compliance.ledger import Capability, _Authority
from pms.domain import AssetClass, Fill, Order, Side

EQ = lambda x: x.asset_class == AssetClass.EQUITY  # noqa: E731


def codes(d):
    return set(d.violations)


def test_clean_buy_and_sell_round_trip(harness):
    h = harness
    h.open(h.profile())
    i = h.idx(lambda x: x.ticker.startswith("GOV"))
    assert h.trade(h.order(i, qty=100)).approved
    assert h.gate.ledger.holdings(0)[i] == 100
    assert h.trade(h.order(i, Side.SELL, qty=40)).approved
    assert h.gate.ledger.holdings(0)[i] == 60
    assert h.gate.ledger.cash(0) < 1_000_000


def test_restricted_list_blocks_buy_and_sell(harness):
    h = harness
    i = h.idx(EQ)
    h.open(h.profile(restricted_tickers=frozenset({h.u.tickers[i]})),
           holdings=np.eye(h.u.n, dtype=np.int64)[i] * 10)
    assert R.R03_RESTRICTED in codes(h.trade(h.order(i, qty=1)))
    assert R.R03_RESTRICTED in codes(h.trade(h.order(i, Side.SELL, qty=1)))


def test_mandate_exclusions(harness):
    h = harness
    i = h.idx(lambda x: x.sector == "Energy")
    j = h.idx(lambda x: x.esg < 40)
    h.open(h.profile(excluded_sectors=frozenset({"Energy"}), min_esg=40.0))
    assert R.R04_EXCLUSION in codes(h.trade(h.order(i)))
    assert R.R04_EXCLUSION in codes(h.trade(h.order(j)))


@pytest.mark.parametrize("score", [1, 2, 3, 4])
def test_suitability_risk_rating(harness, score):
    h = harness
    h.open(h.profile(score=score))
    for x in h.u.instruments:
        d = h.gate.pre_trade(h.order(x.idx, qty=1), h.clean())
        if x.risk_rating > score:
            assert R.R05_RISK in codes(d), x.ticker


def test_complex_product_needs_sophistication(harness):
    h = harness
    i = h.idx(lambda x: x.is_complex)
    h.open(h.profile(sophisticated=False))
    assert R.R05_COMPLEX in codes(h.trade(h.order(i)))


def test_illiquid_needs_long_horizon(harness):
    h = harness
    i = h.idx(lambda x: x.liquidity_tier == 3)
    h.open(h.profile(horizon_years=1.0))
    assert R.R05_HORIZON in codes(h.trade(h.order(i)))


def test_position_sector_growth_and_cash_limits(harness):
    h = harness
    h.open(h.profile(max_position=0.05, max_sector=0.08, max_growth=0.12, min_cash=0.05))
    i = h.idx(EQ)
    big = int(0.06 * 1e6 / h.price[i])
    assert R.R08_POSITION in codes(h.trade(h.order(i, qty=big)))
    # fill sector up to just under cap with two names, third pushes it over
    same = [x.idx for x in h.u.instruments if x.sector == h.u.sector[i]][:3]
    for k in same[:2]:
        assert h.trade(h.order(k, qty=int(0.039 * 1e6 / h.price[k]))).approved
    assert R.R09_SECTOR in codes(h.trade(h.order(same[2], qty=int(0.02 * 1e6 / h.price[same[2]]))))
    other = h.idx(lambda x: EQ(x) and x.sector != h.u.sector[i])
    assert R.R10_GROWTH in codes(h.trade(h.order(other, qty=int(0.045 * 1e6 / h.price[other]))))
    gov = h.idx(lambda x: x.sector == "Sovereign")
    assert R.R07_CASH_FLOOR in codes(h.trade(h.order(gov, qty=int(0.90 * 1e6 / h.price[gov]))))
    assert R.R07_NEG_CASH in codes(h.trade(h.order(gov, qty=int(2.0 * 1e6 / h.price[gov]))))


def test_no_short_selling(harness):
    h = harness
    h.open(h.profile())
    assert R.R06_SHORT in codes(h.trade(h.order(0, Side.SELL, qty=1)))


def test_stale_and_off_market_prices(harness):
    h = harness
    h.open(h.profile())
    gov = h.idx(lambda x: x.sector == "Sovereign")
    h.fresh[gov] = False
    assert R.R12_STALE in codes(h.trade(h.order(gov)))
    h.fresh[gov] = True
    assert R.R12_OFF_MARKET in codes(h.gate.pre_trade(h.order(gov, limit=h.price[gov] * 1.10), h.clean()))


def test_adv_cap_is_firm_wide_across_accounts(harness):
    h = harness
    h.open(h.profile(cid=0, max_position=1.0, max_sector=1.0), cash=1e9)
    h.open(h.profile(cid=1, max_position=1.0, max_sector=1.0), cash=1e9)
    i = h.idx(lambda x: x.sector == "Sovereign")
    cap = int(h.cfg.max_adv_frac * h.u.adv[i])
    assert h.gate.pre_trade(h.order(i, qty=cap - 5, cid=0), h.clean()).approved
    assert R.R11_LIQUIDITY in codes(h.gate.pre_trade(h.order(i, qty=10, cid=1), h.clean()))


def test_kyc_expiry_blocks_buys_allows_sells(harness):
    h = harness
    gov = h.idx(lambda x: x.sector == "Sovereign")
    h.open(h.profile(kyc_expiry_day=0), holdings=np.eye(h.u.n, dtype=np.int64)[gov] * 100)
    assert R.R02_KYC in codes(h.trade(h.order(gov)))
    assert h.trade(h.order(gov, Side.SELL, qty=10)).approved


def test_fail_closed_no_buys_while_account_in_exceedance(harness):
    h = harness
    eq = h.idx(EQ)
    gov = h.idx(lambda x: x.sector == "Sovereign")
    units = int(0.30 * 1e6 / h.price[eq])               # legacy 30% position, cap is 10%
    hold = np.zeros(h.u.n, dtype=np.int64)
    hold[eq] = units
    h.open(h.profile(), cash=700_000.0, holdings=hold)
    assert R.R08_POSITION in codes(h.trade(h.order(gov, qty=10)))
    assert h.trade(h.order(eq, Side.SELL, qty=units // 2)).approved  # cure is allowed


@pytest.mark.parametrize("bad", [
    None, "not an order",
    dict(qty=0), dict(qty=-5), dict(qty=1.5), dict(qty=True), dict(qty=10**12),
    dict(limit_price=float("nan")), dict(limit_price=float("inf")), dict(limit_price=-1.0),
    dict(instrument=-1), dict(instrument=10_000), dict(client_id=999), dict(day=5),
    dict(order_id=""), dict(order_id="x" * 100), dict(side=1),
])
def test_malformed_orders_rejected(harness, bad):
    h = harness
    h.open(h.profile())
    o = bad if not isinstance(bad, dict) else replace(h.order(0, qty=1), **bad)
    d = h.gate.pre_trade(o, h.clean())
    assert not d.approved and R.R01_INTEGRITY in codes(d)


def test_duplicate_order_id(harness):
    h = harness
    h.open(h.profile())
    gov = h.idx(lambda x: x.sector == "Sovereign")
    o = h.order(gov, oid="SAME")
    assert h.gate.pre_trade(o, h.clean()).approved
    assert R.R01_DUPLICATE in codes(h.gate.pre_trade(h.order(gov, oid="SAME"), h.clean()))


def test_tamper_replay_and_forged_fills(harness):
    h = harness
    h.open(h.profile())
    gov = h.idx(lambda x: x.sector == "Sovereign")
    o = h.order(gov, qty=10)
    assert h.gate.pre_trade(o, h.clean()).approved
    f = h.execute(o)
    # tampered order (qty changed after approval)
    assert not h.gate.commit(replace(o, qty=10_000), replace(f, qty=10_000), h.clean()).approved
    # approval consumed by the failed tamper; the original can no longer be committed either
    assert not h.gate.commit(o, f, h.clean()).approved
    o2 = h.order(gov, qty=10)
    assert h.gate.pre_trade(o2, h.clean()).approved
    f2 = h.execute(o2)
    assert not h.gate.commit(o2, replace(f2, qty=11), h.clean()).approved  # forged fill
    o3 = h.order(gov, qty=10)
    assert h.gate.pre_trade(o3, h.clean()).approved
    f3 = h.execute(o3)
    assert h.gate.commit(o3, f3, h.clean()).approved
    assert not h.gate.commit(o3, f3, h.clean()).approved  # replay
    assert h.gate.ledger.holdings(0)[gov] == 10


def test_fill_outside_limit_rejected_at_commit(harness):
    h = harness
    h.open(h.profile())
    gov = h.idx(lambda x: x.sector == "Sovereign")
    o = h.order(gov, qty=10)
    assert h.gate.pre_trade(o, h.clean()).approved
    f = h.execute(o)
    d = h.gate.commit(o, replace(f, price=o.limit_price * 1.01), h.clean())
    assert R.R13_FILL_LIMIT in codes(d)


def test_commit_rechecks_against_live_state(harness):
    """Approved at pre-trade, then cash leaves the account before the fill: commit must block."""
    h = harness
    h.open(h.profile(min_cash=0.0), cash=100_000.0)
    gov = h.idx(lambda x: x.sector == "Sovereign")
    o = h.order(gov, qty=int(90_000 / h.price[gov]))
    assert h.gate.pre_trade(o, h.clean()).approved
    assert h.gate.process_flow(0, -50_000.0, "WITHDRAWAL")
    d = h.gate.commit(o, h.execute(o), h.clean())
    assert not d.approved and R.R07_NEG_CASH in codes(d)


def test_direct_ledger_writes_refused(harness):
    h = harness
    h.open(h.profile())
    with pytest.raises(PermissionError):
        h.gate.ledger.apply_fill(0, 0, 10**6, 1e9, Capability(1, b"\x00" * 32))
    with pytest.raises(PermissionError):
        h.gate.ledger.apply_flow(0, 1e9, None)
    with pytest.raises(PermissionError):
        h.gate.ledger.open_account(7, 1e9, np.zeros(h.u.n), "token")
    view = h.gate.ledger.holdings(0)
    with pytest.raises(ValueError):
        view[0] = 10**6   # read view is immutable
    assert h.gate.ledger.holdings(0)[0] == 0


def test_capability_is_single_use_and_payload_bound():
    a = _Authority()
    cap = a.mint(b"payload")
    assert not a.redeem(cap, b"other payload")
    assert a.redeem(cap, b"payload")
    assert not a.redeem(cap, b"payload")


def test_flow_cannot_overdraw(harness):
    h = harness
    h.open(h.profile(), cash=1000.0)
    assert not h.gate.process_flow(0, -1000.01, "WITHDRAWAL")
    assert not h.gate.process_flow(0, float("nan"), "WITHDRAWAL")
    assert h.gate.process_flow(0, -1000.0, "WITHDRAWAL")
    assert h.gate.ledger.cash(0) == 0.0


def test_every_decision_is_audited(harness):
    h = harness
    h.open(h.profile())
    n0 = len(h.audit)
    h.gate.pre_trade(None, h.clean())
    gov = h.idx(lambda x: x.sector == "Sovereign")
    h.trade(h.order(gov))
    kinds = [e["kind"] for e in list(h.audit.entries())[n0:]]
    assert kinds == ["BLOCK", "APPROVE", "FILL"]
