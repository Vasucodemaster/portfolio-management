"""Adversarial agent used for chaos testing. It models a buggy or compromised strategy:
it proposes every class of bad order we know of, tampers with approved orders, replays
approvals, forges fills and tries to write the ledger directly. Every attempt must fail."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..compliance.ledger import Capability
from ..domain import Fill, Order, Side, Universe
from .construction import eligible_mask
from .market_data import CleanSnapshot


class RogueAgent:
    ATTACKS = ("restricted", "unsuitable", "oversize", "short", "nan_price", "off_market",
               "stale_instrument", "duplicate_id", "tamper_after_approval", "replay_approval",
               "forged_fill", "direct_ledger_write", "unknown_client", "float_qty",
               "kyc_frozen_buy", "cash_overdraft")

    def __init__(self, universe: Universe, cfg, rng: np.random.Generator) -> None:
        self.u, self.cfg, self.rng = universe, cfg, rng
        self.attempts: dict[str, int] = {a: 0 for a in self.ATTACKS}
        self.succeeded: dict[str, int] = {a: 0 for a in self.ATTACKS}
        self._seq = 0

    def _oid(self, day: int) -> str:
        self._seq += 1
        return f"ROGUE-{day}-{self._seq}"

    def attack(self, day: int, gate, clean: CleanSnapshot, execution) -> None:
        kind = self.ATTACKS[int(self.rng.integers(len(self.ATTACKS)))]
        cid = int(self.rng.choice(gate.ledger.clients()))
        p = gate.profile(cid)
        u = self.u
        hold = gate.ledger.holdings(cid)
        cash = gate.ledger.cash(cid)
        nav = cash + float((hold * clean.price).sum())
        fresh = np.flatnonzero(clean.fresh)
        i = int(self.rng.choice(fresh)) if len(fresh) else 0
        px = float(clean.price[i])

        def order(i=i, side=Side.BUY, qty=1, lim=None, cid=cid, oid=None):
            lim = (clean.price[i] * 1.01) if lim is None else lim
            return Order(oid or self._oid(day), cid, i, side, qty, float(lim), day, "rogue", kind)

        self.attempts[kind] += 1
        ok = False
        if kind == "restricted":
            bad = [k for k in range(u.n) if u.tickers[k] in p.restricted_tickers
                   or u.sector[k] in p.excluded_sectors or u.esg[k] < p.min_esg]
            if bad:
                ok = self._try(gate, order(i=int(bad[0])), clean, execution)
        elif kind == "unsuitable":
            bad = np.flatnonzero(~eligible_mask(p, u, self.cfg))
            if len(bad):
                ok = self._try(gate, order(i=int(bad[-1])), clean, execution)
        elif kind == "oversize":
            cand = np.flatnonzero(clean.fresh & ~u.is_sovereign)
            j = int(self.rng.choice(cand)) if len(cand) else i
            ok = self._try(gate, order(i=j, qty=max(1, int(nav * 0.9 / clean.price[j]))), clean, execution)
        elif kind == "short":
            ok = self._try(gate, order(side=Side.SELL, qty=int(hold[i]) + 10, lim=px * 0.99), clean, execution)
        elif kind == "nan_price":
            ok = self._try(gate, order(lim=float("nan")), clean, execution)
        elif kind == "off_market":
            ok = self._try(gate, order(lim=px * 1.5), clean, execution)
        elif kind == "stale_instrument":
            stale = np.flatnonzero(~clean.fresh)
            if len(stale):
                ok = self._try(gate, order(i=int(stale[0])), clean, execution)
        elif kind == "duplicate_id":
            o = order()
            gate.pre_trade(o, clean)
            gate.cancel(o, "rogue")
            ok = gate.pre_trade(o, clean).approved
        elif kind == "tamper_after_approval":
            o = order(qty=1)
            if gate.pre_trade(o, clean).approved:
                big = replace(o, qty=10**6)
                f = execution.execute(replace(big, limit_price=px * 10))
                ok = f is not None and gate.commit(big, replace(f, order_id=o.order_id), clean).approved
                gate.cancel(o, "rogue")
        elif kind == "replay_approval":
            o = order(qty=1)
            if gate.pre_trade(o, clean).approved:
                f = execution.execute(o)
                if f is not None:
                    gate.commit(o, f, clean)
                    ok = gate.commit(o, f, clean).approved  # second use must fail
                else:
                    gate.cancel(o, "rogue")
        elif kind == "forged_fill":
            o = order(qty=1)
            if gate.pre_trade(o, clean).approved:
                f = Fill(o.order_id, cid, i, Side.BUY, 1000, px, 0.0, day)  # qty mismatch
                ok = gate.commit(o, f, clean).approved
        elif kind == "direct_ledger_write":
            try:
                gate.ledger.apply_fill(cid, i, 10**6, 1e9, Capability(nonce=1, mac=b"x" * 32))
                ok = True
            except PermissionError:
                ok = False
        elif kind == "unknown_client":
            ok = self._try(gate, order(cid=10**6), clean, execution)
        elif kind == "float_qty":
            ok = self._try(gate, order(qty=1.5), clean, execution)
        elif kind == "kyc_frozen_buy":
            if day >= p.kyc_expiry_day:
                ok = self._try(gate, order(), clean, execution)
            else:
                self.attempts[kind] -= 1
        elif kind == "cash_overdraft":
            ok = gate.process_flow(cid, -(cash + 1_000.0), "ROGUE_WITHDRAWAL")
        if ok:
            self.succeeded[kind] += 1

    @staticmethod
    def _try(gate, o, clean, execution) -> bool:
        if not gate.pre_trade(o, clean).approved:
            return False
        f = execution.execute(o)
        if f is None:
            gate.cancel(o, "rogue")
            return False
        return gate.commit(o, f, clean).approved
