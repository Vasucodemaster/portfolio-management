"""The compliance gate: the ONLY component able to mutate the ledger.

Two-phase protocol for every order:
  1. pre_trade(order)  -> rules evaluated at the limit price (worst case). Approval records the
                          exact order and reserves ADV capacity.
  2. commit(order, fill) -> the order must match what was approved byte-for-byte, the fill must
                          respect the limit, and ALL rules are re-evaluated on the live ledger at
                          the actual fill price. Only then is a single-use capability minted and
                          the ledger written. Every decision is hash-chained into the audit log.
Portfolio agents propose; they never write.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np

from ..agents.market_data import CleanSnapshot
from ..audit import AuditLog
from ..config import SimConfig
from ..domain import ClientProfile, Decision, Fill, Order, Side, Universe
from . import rules
from .ledger import Ledger, _Authority


@dataclass
class _Approval:
    key: tuple
    committed: bool = False


class ComplianceGate:
    def __init__(self, universe: Universe, cfg: SimConfig, audit: AuditLog) -> None:
        self.u = universe
        self.cfg = cfg
        self.audit = audit
        self.__auth = _Authority()
        self.ledger = Ledger(universe.n, self.__auth)
        self._profiles: dict[int, ClientProfile] = {}
        self._approvals: dict[str, _Approval] = {}
        self._day = -1
        self._adv_used = np.zeros(universe.n, dtype=np.int64)
        self.stats = Counter()
        self.block_reasons: Counter = Counter()
        self.block_by_origin: Counter = Counter()

    # ---- read API -------------------------------------------------------------
    def profile(self, cid: int) -> ClientProfile:
        return self._profiles[cid]

    def adv_used(self) -> np.ndarray:
        return self._adv_used.copy()

    # ---- lifecycle --------------------------------------------------------------
    def start_day(self, day: int) -> None:
        if day <= self._day:
            raise ValueError("days must advance monotonically")
        self._day = day
        self._adv_used[:] = 0

    def open_account(self, profile: ClientProfile, cash: float, holdings: np.ndarray) -> None:
        cash = round(float(cash), 2)
        h = tuple(int(x) for x in holdings)
        if cash < 0 or min(h) < 0:
            raise ValueError("cannot open account with negative balances")
        cap = self.__auth.mint(Ledger.payload("OPEN", profile.client_id, cash, h))
        self.ledger.open_account(profile.client_id, cash, np.array(h), cap)
        self._profiles[profile.client_id] = profile
        self.audit.append("OPEN", self._day, client=profile.client_id, cash=cash,
                          holdings=list(h), profile=profile.to_json())

    def update_profile(self, profile: ClientProfile, cause: str) -> None:
        old = self._profiles[profile.client_id]
        if profile.version <= old.version:
            raise ValueError("profile versions must increase")
        self._profiles[profile.client_id] = profile
        self.audit.append("PROFILE", self._day, client=profile.client_id, cause=cause,
                          profile=profile.to_json())

    def process_flow(self, cid: int, amount: float, kind: str) -> bool:
        """Deposits, withdrawals, interest. Hard rule: cash never goes negative."""
        amount = round(float(amount), 2)
        if not np.isfinite(amount) or self.ledger.cash(cid) + amount < 0:
            self.stats["flow_refused"] += 1
            self.audit.append("FLOW_REFUSED", self._day, client=cid, amount=amount, flow=kind)
            return False
        cap = self.__auth.mint(Ledger.payload("FLOW", cid, amount))
        self.ledger.apply_flow(cid, amount, cap)
        self.audit.append("FLOW", self._day, client=cid, amount=amount, flow=kind)
        return True

    # ---- trading -----------------------------------------------------------------
    def _block(self, order: object, phase: str, violations: list[str]) -> Decision:
        self.stats[f"blocked_{phase}"] += 1
        origin = getattr(order, "origin", "?")
        for v in violations:
            self.block_reasons[v] += 1
        self.block_by_origin[str(origin)] += 1
        self.audit.append("BLOCK", self._day, phase=phase, order=_order_json(order),
                          violations=sorted(set(violations)))
        return Decision(False, tuple(sorted(set(violations))))

    def pre_trade(self, order: object, clean: CleanSnapshot) -> Decision:
        self.stats["proposed"] += 1
        v = rules.check_integrity(order, self._day, self.u.n, self._profiles)
        if v:
            return self._block(order, "pre", v)
        if order.order_id in self._approvals:
            return self._block(order, "pre", [rules.R01_DUPLICATE])
        cid = order.client_id
        p = self._profiles[cid]
        fee_cap = order.qty * order.limit_price * self.cfg.fee_bps / 1e4
        delta = rules.cash_delta(order.side, order.qty, order.limit_price, round(fee_cap + 0.01, 2))
        v = rules.evaluate(order, order.limit_price, delta, self.ledger.holdings(cid),
                           self.ledger.cash(cid), p, self.u, self.cfg, clean.price, clean.fresh,
                           self._adv_used)
        if v:
            return self._block(order, "pre", v)
        self._approvals[order.order_id] = _Approval(order.key())
        self._adv_used[order.instrument] += order.qty
        self.stats["approved"] += 1
        self.audit.append("APPROVE", self._day, order=_order_json(order))
        return Decision(True)

    @staticmethod
    def _approved_qty(a: _Approval) -> int:
        return int(a.key[4])

    def cancel(self, order: Order, reason: str) -> None:
        """Execution could not fill (e.g. limit not reachable): release reserved capacity."""
        a = self._approvals.get(order.order_id)
        if a is None or a.committed or a.key != order.key():
            self.stats["bad_cancel"] += 1
            return
        a.committed = True  # consumed; cannot be committed later
        self._adv_used[order.instrument] -= order.qty
        self.stats["unfilled"] += 1
        self.audit.append("UNFILLED", self._day, order_id=order.order_id, reason=reason)

    def commit(self, order: Order, fill: Fill, clean: CleanSnapshot) -> Decision:
        a = self._approvals.get(getattr(order, "order_id", None))
        if a is None or a.committed or a.key != order.key():
            self.stats["tamper_or_replay"] += 1
            if a is not None and not a.committed:
                # Tampering voids the approval: the original order can no longer be committed.
                a.committed = True
                self._adv_used[int(a.key[2])] -= self._approved_qty(a)
            return self._block(order, "commit", [rules.R01_INTEGRITY])
        if (not isinstance(fill, Fill) or fill.order_id != order.order_id or fill.client_id != order.client_id
                or fill.instrument != order.instrument or fill.side != order.side
                or fill.qty != order.qty or fill.day != self._day
                or not np.isfinite(fill.price) or fill.price <= 0
                or not np.isfinite(fill.fee) or fill.fee < 0):
            a.committed = True
            self._adv_used[order.instrument] -= order.qty
            return self._block(order, "commit", [rules.R01_INTEGRITY])
        a.committed = True
        v = []
        if (order.side == Side.BUY and fill.price > order.limit_price + 1e-12) or \
           (order.side == Side.SELL and fill.price < order.limit_price - 1e-12):
            v.append(rules.R13_FILL_LIMIT)
        cid = order.client_id
        delta = rules.cash_delta(order.side, order.qty, fill.price, fill.fee)
        # ADV for this order is already reserved; evaluate against usage excluding itself.
        adv = self._adv_used.copy()
        adv[order.instrument] -= order.qty
        v += rules.evaluate(order, fill.price, delta, self.ledger.holdings(cid), self.ledger.cash(cid),
                            self._profiles[cid], self.u, self.cfg, clean.price, clean.fresh, adv)
        if v:
            self._adv_used[order.instrument] -= order.qty
            return self._block(order, "commit", v)
        signed = order.qty * int(order.side)
        cap = self.__auth.mint(Ledger.payload("FILL", cid, order.instrument, signed, delta))
        self.ledger.apply_fill(cid, order.instrument, signed, delta, cap)
        self.stats["filled"] += 1
        self.audit.append("FILL", self._day, order=_order_json(order), price=float(fill.price),
                          fee=float(fill.fee), cash_delta=delta)
        return Decision(True)


def _order_json(o: object) -> dict:
    if not isinstance(o, Order):
        return {"malformed": repr(o)[:200]}
    def num(x):
        try:
            return float(x)
        except Exception:  # noqa: BLE001
            return repr(x)[:40]
    return {"id": str(o.order_id)[:64], "client": num(o.client_id), "instrument": num(o.instrument),
            "side": num(o.side), "qty": num(o.qty), "limit": num(o.limit_price), "day": num(o.day),
            "origin": str(o.origin)[:32], "reason": str(o.reason)[:64]}
