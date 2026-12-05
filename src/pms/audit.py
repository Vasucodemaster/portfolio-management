"""Append-only, hash-chained audit log. Any edit, deletion or reordering breaks the chain."""
from __future__ import annotations

import hashlib
import json
from typing import Iterable

GENESIS = "0" * 64


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=True)


class AuditLog:
    def __init__(self) -> None:
        self._entries: list[str] = []
        self._hashes: list[str] = []

    def append(self, kind: str, day: int, **payload) -> str:
        prev = self._hashes[-1] if self._hashes else GENESIS
        body = _canon({"seq": len(self._entries), "kind": kind, "day": int(day), "prev": prev, **payload})
        h = hashlib.sha256(body.encode()).hexdigest()
        self._entries.append(body)
        self._hashes.append(h)
        return h

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def head(self) -> str:
        return self._hashes[-1] if self._hashes else GENESIS

    def entries(self) -> Iterable[dict]:
        return (json.loads(e) for e in self._entries)

    def raw(self) -> list[tuple[str, str]]:
        return list(zip(self._entries, self._hashes))

    def write_jsonl(self, path: str) -> None:
        with open(path, "w") as f:
            for body, h in zip(self._entries, self._hashes):
                f.write(f'{{"hash":"{h}","entry":{body}}}\n')


def verify_chain(raw: list[tuple[str, str]]) -> tuple[bool, int]:
    """Returns (ok, first_bad_index). Recomputes every hash and back-link."""
    prev = GENESIS
    for i, (body, h) in enumerate(raw):
        if hashlib.sha256(body.encode()).hexdigest() != h:
            return False, i
        e = json.loads(body)
        if e.get("prev") != prev or e.get("seq") != i:
            return False, i
        prev = h
    return True, -1
