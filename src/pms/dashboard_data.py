"""Read model for the dashboard backend (pms.server).

A `RunData` is built either from the files a finished `make run` leaves in results/ (summary.json,
nav.npz, audit_log.jsonl, accounts_layout.json) or straight from an in-memory simulation started by the
server. Both paths go through the same code: holdings are rebuilt by replaying the hash-chained audit log
(OPEN + FILL entries), and the chain itself is re-verified, so the dashboard shows what the log proves
rather than what the summary claims. Nothing here writes to results/ or changes the simulation.
"""
from __future__ import annotations

import json
import os
import time
from collections import Counter, defaultdict

import numpy as np

from .audit import verify_chain
from .config import SimConfig
from .layout import build_accounts_layout, client_key
from .market import generate_market
from .metrics import ANN, twr_returns

_H = len('{"hash":"')
_BODY = _H + 64 + len('","entry":')


def read_audit_jsonl(path: str) -> list[tuple[str, str]]:
    """(body, hash) pairs exactly as hashed, so verify_chain() can recompute every link."""
    raw = []
    with open(path) as f:
        for line in f:
            line = line.rstrip("\n")
            if line:
                raw.append((line[_BODY:-1], line[_H:_H + 64]))
    return raw


def _f(x, nd=6):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, nd) if np.isfinite(x) else None


def _int_or_none(x):
    return int(x) if isinstance(x, (int, float)) and np.isfinite(x) else None


class RunData:
    def __init__(self, *, summary: dict, nav: np.ndarray, flows: np.ndarray, raw: list[tuple[str, str]],
                 layout: dict | None, universe, last_prices: np.ndarray, source: str):
        t = time.perf_counter()
        self.summary, self.nav, self.flows, self.layout = summary, nav, flows, layout
        self.universe, self.source = universe, source
        self.C, self.D = nav.shape
        self.tickers = list(universe.tickers)
        self.chain_ok, self.chain_first_bad = verify_chain(raw)
        self.audit_head = raw[-1][1] if raw else "0" * 64
        self.entries = [json.loads(b) for b, _ in raw]
        self._index(last_prices)
        self._stats()
        self.build_seconds = time.perf_counter() - t

    # ------------------------------------------------------------------ constructors
    @classmethod
    def from_results(cls, results: str = "results") -> "RunData":
        with open(os.path.join(results, "summary.json")) as f:
            summary = json.load(f)
        npz = np.load(os.path.join(results, "nav.npz"))
        nav, flows = npz["nav"], npz["flows"]
        layout = None
        lp = os.path.join(results, "accounts_layout.json")
        if os.path.exists(lp):
            with open(lp) as f:
                layout = json.load(f)
        cfg = SimConfig(seed=int(summary["config"]["seed"]), n_clients=nav.shape[0], n_days=nav.shape[1])
        # The market is seeded and deterministic: regenerate it for instrument metadata and closing prices.
        rng_mkt = np.random.default_rng(np.random.SeedSequence(cfg.seed).spawn(4)[0])
        universe, paths = generate_market(cfg, rng_mkt)
        return cls(summary=summary, nav=nav, flows=flows, raw=read_audit_jsonl(os.path.join(results, "audit_log.jsonl")),
                   layout=layout, universe=universe, last_prices=paths.true_price(cfg.n_days - 1),
                   source=f"files:{os.path.abspath(results)}")

    @classmethod
    def from_simulation(cls, cfg: SimConfig) -> "RunData":
        from .cli import _run  # same pipeline as `python -m pms.cli run`: simulate, verify, summarise
        s, res = _run(cfg)
        layout = build_accounts_layout(res, s["compliance"]["breaches_independent_audit"])
        return cls(summary=json.loads(json.dumps(s, default=str)), nav=res.nav, flows=res.flows,
                   raw=res.audit.raw(), layout=layout, universe=res.universe,
                   last_prices=res.paths.true_price(cfg.n_days - 1), source="live-simulation")

    # ------------------------------------------------------------------ indexing
    def _ticker(self, i) -> str:
        i = _int_or_none(i)
        return self.tickers[i] if i is not None and 0 <= i < len(self.tickers) else str(i)

    def _client(self, c) -> int | None:
        c = _int_or_none(c)
        return c if c is not None and 0 <= c < self.C else None

    def _index(self, last_prices: np.ndarray) -> None:
        C, N = self.C, len(self.tickers)
        self.profiles: dict[int, dict] = {}
        self.holdings = np.zeros((C, N))
        self.by_client: dict[int, list[int]] = defaultdict(list)
        self.fills, self.blocks_pm, self.blocks_rogue = Counter(), Counter(), Counter()
        self.profile_changes: dict[int, list] = defaultdict(list)
        self.flow_counts = Counter()
        self.refused_flows, self.blocked = [], []
        self.blocks_by_day = np.zeros(self.D, dtype=int)
        self.fills_by_day = np.zeros(self.D, dtype=int)
        self.kind_counts = Counter()
        for pos, e in enumerate(self.entries):
            k = e["kind"]
            self.kind_counts[k] += 1
            day = min(max(int(e.get("day", 0)), 0), self.D - 1)
            o = e.get("order") or {}
            c = self._client(e["client"] if "client" in e else o.get("client"))
            if c is not None:
                self.by_client[c].append(pos)
            if k == "OPEN" and c is not None:
                self.profiles[c] = e["profile"]
                self.holdings[c] = np.asarray(e["holdings"], dtype=float)
            elif k == "PROFILE" and c is not None:
                self.profiles[c] = e["profile"]
                self.profile_changes[c].append({"day": e["day"], "cause": e.get("cause"),
                                                "risk_score": e["profile"]["risk_score"]})
            elif k == "FILL" and c is not None:
                self.fills[c] += 1
                self.fills_by_day[day] += 1
                i = _int_or_none(o.get("instrument"))
                if i is not None and 0 <= i < N:
                    self.holdings[c, i] += float(o["side"]) * float(o["qty"])
            elif k == "BLOCK":
                origin = str(o.get("origin", "?"))
                if c is not None:
                    (self.blocks_rogue if origin == "rogue" else self.blocks_pm)[c] += 1
                self.blocks_by_day[day] += 1
                qty = o.get("qty")
                side = o.get("side")
                self.blocked.append({
                    "seq": e["seq"], "day": e["day"], "phase": e.get("phase"), "origin": origin,
                    "id": str(o.get("id", "")), "client": client_key(c) if c is not None else str(o.get("client")),
                    "instrument": self._ticker(o.get("instrument")),
                    "side": "BUY" if isinstance(side, (int, float)) and side > 0 else "SELL",
                    "qty": _f(qty, 4) if isinstance(qty, (int, float)) else str(qty),
                    "limit": _f(o.get("limit"), 4), "reason": o.get("reason"),
                    "violations": list(e.get("violations", [])),
                })
            elif k == "FLOW":
                self.flow_counts[e["flow"]] += 1
            elif k == "FLOW_REFUSED":
                self.refused_flows.append({"day": e["day"], "client": client_key(c) if c is not None else None,
                                           "flow": e["flow"], "amount": e["amount"]})
        self.last_prices = np.nan_to_num(np.asarray(last_prices, dtype=float))

    def _stats(self) -> None:
        r = twr_returns(self.nav, self.flows)
        rf = (1 + SimConfig().cash_rate) ** (1 / ANN) - 1
        sd = r.std(axis=1, ddof=1) if r.shape[1] > 1 else np.zeros(self.C)
        self.vol = sd * np.sqrt(ANN)
        self.sharpe = (r.mean(axis=1) - rf) / np.maximum(sd, 1e-12) * np.sqrt(ANN)
        w = np.cumprod(1 + r, axis=1)
        self.mdd = (w / np.maximum.accumulate(w, axis=1) - 1).min(axis=1) if w.size else np.zeros(self.C)
        self.cagr = w[:, -1] ** (ANN / max(r.shape[1], 1)) - 1 if w.size else np.zeros(self.C)
        self.growth = np.concatenate([np.ones((self.C, 1)), w], axis=1)

    # ------------------------------------------------------------------ views (all JSON-safe)
    @property
    def breaches(self) -> int:
        return int(self.summary["compliance"]["breaches_independent_audit"])

    def _money(self, field: str, c: int, fallback: float) -> float:
        if self.layout and field in self.layout:
            return float(self.layout[field][client_key(c)])
        return float(fallback)

    def account_row(self, c: int) -> dict:
        p = self.profiles.get(c, {})
        initial = self._money("initial_values", c, self.nav[c, 0] - self.flows[c, 0])
        final = self._money("final_values", c, self.nav[c, -1])
        net = self._money("net_external_flows", c, self.flows[c].sum())
        return {
            "id": client_key(c), "index": c, "risk_score": int(p.get("risk_score", 0)),
            "target_vol": _f(p.get("target_vol")), "horizon_years": p.get("horizon_years"),
            "sophisticated": bool(p.get("sophisticated", False)),
            "initial_value": round(initial, 2), "final_value": round(final, 2), "net_flows": round(net, 2),
            "pnl": round(final - initial - net, 2),
            "cagr": _f(self.cagr[c]), "vol": _f(self.vol[c]), "sharpe": _f(self.sharpe[c]),
            "max_drawdown": _f(self.mdd[c]),
            "fills": self.fills[c], "blocked_pm": self.blocks_pm[c], "blocked_rogue": self.blocks_rogue[c],
            "profile_changes": len(self.profile_changes.get(c, [])),
            "breaches": 0 if self.breaches == 0 else None,
        }

    def accounts(self) -> list[dict]:
        """All rows plus a ~48-point growth sparkline per account (time-weighted, starts at 1.0)."""
        idx = np.unique(np.linspace(0, self.D - 1, min(48, self.D)).astype(int))
        return [{**self.account_row(c), "spark": np.round(self.growth[c, idx], 4).tolist()} for c in range(self.C)]

    def account_detail(self, c: int, events_limit: int = 200) -> dict:
        h = self.holdings[c]
        val = h * self.last_prices
        nav_last = float(self.nav[c, -1])
        insts = self.universe.instruments
        holdings = [{"ticker": insts[i].ticker, "sector": insts[i].sector, "asset_class": insts[i].asset_class.name,
                     "risk_rating": int(insts[i].risk_rating), "qty": _f(h[i], 4), "price": _f(self.last_prices[i], 4),
                     "value": round(float(val[i]), 2), "weight": _f(val[i] / nav_last if nav_last else 0)}
                    for i in np.argsort(-val) if abs(h[i]) > 1e-9]
        events = []
        for pos in reversed(self.by_client.get(c, [])):
            e = self.entries[pos]
            if e["kind"] in ("APPROVE",):
                continue
            o = e.get("order") or {}
            ev = {"seq": e["seq"], "day": e["day"], "kind": e["kind"]}
            if o:
                ev.update(origin=o.get("origin"), instrument=self._ticker(o.get("instrument")),
                          side="BUY" if (o.get("side") or 0) > 0 else "SELL", qty=_f(o.get("qty"), 4))
            if "price" in e:
                ev["price"] = _f(e["price"], 4)
            if "violations" in e:
                ev["violations"] = e["violations"]
            if "flow" in e:
                ev.update(flow=e["flow"], amount=e.get("amount"))
            if "cause" in e:
                ev["cause"] = e["cause"]
            events.append(ev)
            if len(events) >= events_limit:
                break
        return {
            **self.account_row(c),
            "profile": self.profiles.get(c, {}),
            "profile_history": self.profile_changes.get(c, []),
            "holdings": holdings,
            "cash_implied": round(nav_last - float(val.sum()), 2),
            "series": {"nav": np.round(self.nav[c], 2).tolist(), "growth": np.round(self.growth[c], 5).tolist(),
                       "flows": np.round(self.flows[c], 2).tolist()},
            "events": events,
        }

    def summary_view(self) -> dict:
        s = self.summary
        return {
            "source": self.source, "config": s["config"],
            "compliance": {**s["compliance"], "chain_reverified": bool(self.chain_ok),
                           "chain_first_bad": int(self.chain_first_bad)},
            "performance": s["performance"], "market": s.get("market", {}), "runtime": s.get("runtime", {}),
            "rogue": s.get("rogue"), "verification": s.get("verification", {}),
            "layout": {k: v for k, v in (self.layout or {}).items() if not isinstance(v, dict)},
            "flows": {"by_type": dict(self.flow_counts), "refused": self.refused_flows},
            "series": {
                "total_nav": np.round(self.nav.sum(axis=0), 2).tolist(),
                "total_flows_cum": np.round(np.cumsum(self.flows.sum(axis=0)), 2).tolist(),
                "median_growth": np.round(np.median(self.growth, axis=0), 5).tolist(),
                "p10_growth": np.round(np.percentile(self.growth, 10, axis=0), 5).tolist(),
                "p90_growth": np.round(np.percentile(self.growth, 90, axis=0), 5).tolist(),
                "blocks_by_day": self.blocks_by_day.tolist(), "fills_by_day": self.fills_by_day.tolist(),
            },
        }

    def blocked_orders(self, origin: str | None = None, rule: str | None = None, client: str | None = None) -> list:
        out = self.blocked
        if origin:
            out = [b for b in out if b["origin"] == origin]
        if rule:
            out = [b for b in out if rule in b["violations"]]
        if client:
            out = [b for b in out if b["client"] == client]
        return out

    def audit_status(self) -> dict:
        return {"chain_intact": bool(self.chain_ok), "first_bad_entry": int(self.chain_first_bad),
                "entries": len(self.entries), "head": self.audit_head, "by_kind": dict(self.kind_counts),
                "summary_head": self.summary["compliance"].get("audit_head"),
                "ledger_replay_parity": self.summary["compliance"].get("ledger_replay_parity"),
                "breaches_independent_audit": self.breaches}
