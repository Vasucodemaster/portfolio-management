"""Independent post-hoc auditor (N-version check).

Re-derives every account from the hash-chained audit log alone and re-checks every executed
trade with a separate, deliberately plain implementation of the mandate rules (it does not
import the gate's rule engine). Also proves the ledger equals the replayed book.
"""
from __future__ import annotations

import json
from collections import defaultdict

import numpy as np

from .audit import verify_chain
from .domain import AssetClass

TOL = 1e-9


def verify_run(audit_raw, clean_prices: np.ndarray, fresh: np.ndarray, universe, cfg, ledger=None) -> dict:
    chain_ok, bad_idx = verify_chain(audit_raw)
    insts = universe.instruments
    hold: dict[int, list[int]] = {}
    cash: dict[int, float] = {}
    prof: dict[int, dict] = {}
    adv_used = defaultdict(int)
    breaches: list[str] = []
    n_fills = n_buys = 0

    def breach(msg: str) -> None:
        breaches.append(msg)

    for body, _h in audit_raw:
        e = json.loads(body)
        k, day = e["kind"], e["day"]
        if k == "OPEN":
            c = e["client"]
            hold[c] = list(e["holdings"])
            cash[c] = e["cash"]
            prof[c] = e["profile"]
        elif k == "PROFILE":
            prof[e["client"]] = e["profile"]
        elif k == "FLOW":
            c = e["client"]
            cash[c] = round(cash[c] + e["amount"], 2)
            if cash[c] < -TOL:
                breach(f"day {day} client {c}: flow overdrew cash")
        elif k == "FILL":
            n_fills += 1
            o = e["order"]
            c, i, q, side = int(o["client"]), int(o["instrument"]), o["qty"], int(o["side"])
            p = prof[c]
            ins = insts[i]
            px, fee = e["price"], e["fee"]
            tag = f"day {day} order {o['id']}"
            if q != int(q) or q <= 0:
                breach(f"{tag}: bad qty")
            q = int(q)
            if ins.ticker in p["restricted_tickers"]:
                breach(f"{tag}: traded restricted ticker {ins.ticker}")
            if not fresh[day, i]:
                breach(f"{tag}: traded on unvalidated price")
            if abs(o["limit"] / clean_prices[day, i] - 1) > cfg.price_tolerance + TOL:
                breach(f"{tag}: limit off market")
            if side == 1 and px > o["limit"] + 1e-12 or side == -1 and px < o["limit"] - 1e-12:
                breach(f"{tag}: fill outside limit")
            adv_used[(day, i)] += q
            if adv_used[(day, i)] > cfg.max_adv_frac * ins.adv:
                breach(f"{tag}: ADV participation exceeded")
            expected = round((-q * px - fee) if side == 1 else (q * px - fee), 2)
            if abs(expected - e["cash_delta"]) > 0.005:
                breach(f"{tag}: cash settlement mismatch")
            if side == -1:
                if q > hold[c][i]:
                    breach(f"{tag}: short sale")
                hold[c][i] -= q
            else:
                n_buys += 1
                if day >= p["kyc_expiry_day"]:
                    breach(f"{tag}: buy with expired KYC")
                if ins.sector in p["excluded_sectors"] or ins.esg < p["min_esg"]:
                    breach(f"{tag}: buy violates mandate exclusion")
                if ins.risk_rating > p["max_risk_rating"]:
                    breach(f"{tag}: unsuitable risk rating")
                if ins.is_complex and not p["sophisticated"]:
                    breach(f"{tag}: complex product to non-sophisticated client")
                if ins.liquidity_tier >= 3 and p["horizon_years"] < cfg.min_horizon_illiquid:
                    breach(f"{tag}: illiquid product vs short horizon")
                hold[c][i] += q
            cash[c] = round(cash[c] + e["cash_delta"], 2)
            if cash[c] < -TOL:
                breach(f"{tag}: negative cash")
            if side == 1:
                vals = [hold[c][j] * (px if j == i else clean_prices[day, j]) for j in range(len(insts))]
                nav = cash[c] + sum(vals)
                if cash[c] < p["min_cash"] * nav - TOL:
                    breach(f"{tag}: cash reserve breached by purchase")
                growth = 0.0
                sectors: dict[str, float] = defaultdict(float)
                for j, v in enumerate(vals):
                    w = v / nav
                    sj = insts[j]
                    if sj.sector != "Sovereign" and w > p["max_position"] + TOL:
                        breach(f"{tag}: position limit {sj.ticker} {w:.4f}")
                    if sj.asset_class == AssetClass.EQUITY:
                        sectors[sj.sector] += w
                    if sj.asset_class != AssetClass.BOND:
                        growth += w
                if any(s > p["max_sector"] + TOL for s in sectors.values()):
                    breach(f"{tag}: sector limit")
                if growth > p["max_growth"] + TOL:
                    breach(f"{tag}: growth-asset limit")

    if any(x < 0 for c in hold for x in hold[c]):
        breach("negative position in replayed book")
    parity = None
    if ledger is not None:
        parity = all(
            list(ledger.holdings(c)) == hold[c] and abs(ledger.cash(c) - cash[c]) < 0.005
            for c in hold
        )
    return {"chain_ok": chain_ok, "chain_first_bad": bad_idx, "fills_checked": n_fills,
            "buys_checked": n_buys, "breaches": len(breaches), "breach_examples": breaches[:20],
            "ledger_parity": parity}
