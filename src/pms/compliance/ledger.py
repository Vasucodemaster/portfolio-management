"""Book of record. Reads are open to every agent; writes require a single-use capability
token minted by the compliance gate. An agent that calls the ledger directly is refused."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Capability:
    nonce: int
    mac: bytes


class _Authority:
    """Mints and redeems HMAC capabilities. Lives inside the gate; the key never leaves it."""

    def __init__(self) -> None:
        self.__key = secrets.token_bytes(32)
        self._next = 0
        self._spent: set[int] = set()

    def _mac(self, nonce: int, payload: bytes) -> bytes:
        return hmac.new(self.__key, nonce.to_bytes(8, "big") + payload, hashlib.sha256).digest()

    def mint(self, payload: bytes) -> Capability:
        self._next += 1
        return Capability(self._next, self._mac(self._next, payload))

    def redeem(self, cap: object, payload: bytes) -> bool:
        if not isinstance(cap, Capability) or cap.nonce in self._spent:
            return False
        if not hmac.compare_digest(cap.mac, self._mac(cap.nonce, payload)):
            return False
        self._spent.add(cap.nonce)
        return True


class Ledger:
    def __init__(self, n_instruments: int, authority: _Authority) -> None:
        self._n = n_instruments
        self._auth = authority
        self._hold: dict[int, np.ndarray] = {}
        self._cash: dict[int, float] = {}
        self.refused_writes = 0

    # ---- reads (any agent) -------------------------------------------------
    def holdings(self, cid: int) -> np.ndarray:
        h = self._hold[cid].copy()
        h.flags.writeable = False
        return h

    def cash(self, cid: int) -> float:
        return self._cash[cid]

    def clients(self) -> list[int]:
        return sorted(self._hold)

    # ---- writes (capability required) ---------------------------------------
    def _check(self, cap: object, payload: bytes) -> None:
        if not self._auth.redeem(cap, payload):
            self.refused_writes += 1
            raise PermissionError("ledger write without a valid single-use compliance capability")

    @staticmethod
    def payload(*fields) -> bytes:
        return repr(tuple(fields)).encode()

    def open_account(self, cid: int, cash: float, holdings: np.ndarray, cap: object) -> None:
        self._check(cap, self.payload("OPEN", cid, cash, tuple(int(x) for x in holdings)))
        if cid in self._hold:
            raise ValueError("account exists")
        self._hold[cid] = np.asarray(holdings, dtype=np.int64).copy()
        self._cash[cid] = float(cash)

    def apply_flow(self, cid: int, amount: float, cap: object) -> None:
        self._check(cap, self.payload("FLOW", cid, amount))
        self._cash[cid] = round(self._cash[cid] + amount, 2)

    def apply_fill(self, cid: int, instrument: int, signed_qty: int, cash_delta: float, cap: object) -> None:
        self._check(cap, self.payload("FILL", cid, instrument, signed_qty, cash_delta))
        self._hold[cid][instrument] += signed_qty
        self._cash[cid] = round(self._cash[cid] + cash_delta, 2)
