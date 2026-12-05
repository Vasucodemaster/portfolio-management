"""Daily event loop wiring the agents together.

    feed -> MarketDataAgent (validate) -> ResearchAgent (risk/signals)
         -> client lifecycle events (flows, profile changes, KYC) via the gate
         -> per account: PortfolioManager proposes -> Gate pre-trade -> Execution -> Gate commit
         -> optional RogueAgent attacks -> NAV / exceedance monitoring
"""
from __future__ import annotations

import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import numpy as np

from .agents.execution import ExecutionAgent
from .agents.manager import PortfolioManager
from .agents.market_data import MarketDataAgent
from .agents.research import ResearchAgent
from .agents.rogue import RogueAgent
from .audit import AuditLog
from .clients import ClientBook, apply_profile_event, generate_clients
from .compliance.gate import ComplianceGate
from .compliance.rules import portfolio_limit_violations
from .config import SimConfig
from .domain import Side
from .market import MarketFeed, MarketPaths, generate_market
from .agents.construction import eligible_mask


@dataclass
class RunResult:
    cfg: SimConfig
    universe: object
    paths: MarketPaths
    book: ClientBook
    gate: ComplianceGate
    audit: AuditLog
    nav: np.ndarray            # (clients, days) end-of-day NAV at validated prices
    flows: np.ndarray          # (clients, days) external flows booked that day
    clean_prices: np.ndarray   # (days, instruments)
    fresh: np.ndarray          # (days, instruments)
    exceed_days: np.ndarray    # (clients,) days with any passive limit exceedance
    max_exceed_streak: np.ndarray
    ineligible_days: np.ndarray
    withdrawal_wait: list = field(default_factory=list)
    pm_triggers: dict = field(default_factory=dict)
    pm_orders: Counter = field(default_factory=Counter)
    rogue: RogueAgent | None = None
    data_rejections: dict = field(default_factory=dict)
    feed_faults: dict = field(default_factory=dict)
    runtime_s: float = 0.0
    day_latency_ms: list = field(default_factory=list)


def run_simulation(cfg: SimConfig) -> RunResult:
    t0 = time.perf_counter()
    ss = np.random.SeedSequence(cfg.seed).spawn(4)
    rng_mkt, rng_cli, rng_feed, rng_rogue = (np.random.default_rng(s) for s in ss)
    universe, paths = generate_market(cfg, rng_mkt)
    book = generate_clients(cfg, universe, rng_cli)
    feed = MarketFeed(paths, cfg.feed_fault_rate, rng_feed)
    mda = MarketDataAgent(feed.history())
    research = ResearchAgent(feed.history(), universe.is_growth)
    audit = AuditLog()
    gate = ComplianceGate(universe, cfg, audit)
    pm = PortfolioManager(universe, cfg)
    ex = ExecutionAgent(paths, universe, cfg)
    rogue = RogueAgent(universe, cfg, rng_rogue) if cfg.rogue_rate > 0 else None

    C, D, N = cfg.n_clients, cfg.n_days, universe.n
    nav = np.zeros((C, D))
    flows = np.zeros((C, D))
    clean_px = np.zeros((D, N))
    fresh_m = np.zeros((D, N), dtype=bool)
    exceed_days = np.zeros(C, dtype=np.int64)
    streak = np.zeros(C, dtype=np.int64)
    max_streak = np.zeros(C, dtype=np.int64)
    inelig_days = np.zeros(C, dtype=np.int64)
    pending = np.zeros(C)
    pending_since = np.full(C, -1)
    waits: list[int] = []
    events_by_day = defaultdict(list)
    for ev in book.events:
        events_by_day[ev.day].append(ev)
    pm_orders = Counter()
    lat = []
    daily_rate = (1 + cfg.cash_rate) ** (1 / 252) - 1

    def nav_of(cid: int, px: np.ndarray) -> float:
        return gate.ledger.cash(cid) + float((gate.ledger.holdings(cid) * px).sum())

    def pay_withdrawals(day: int) -> None:
        for c in range(C):
            if pending[c] > 0 and gate.ledger.cash(c) >= pending[c]:
                if gate.process_flow(c, -pending[c], "WITHDRAWAL"):
                    flows[c, day] -= round(pending[c], 2)
                    waits.append(day - pending_since[c])
                    pending[c], pending_since[c] = 0.0, -1

    for day in range(D):
        td = time.perf_counter()
        gate.start_day(day)
        clean = mda.ingest(feed.snapshot(day))
        research.update(clean)
        view = research.view()
        clean_px[day], fresh_m[day] = clean.price, clean.fresh

        if day == 0:
            for c, prof in enumerate(book.profiles):
                units = np.floor(book.legacy_value[c] / clean.price).astype(np.int64)
                gate.open_account(prof, book.initial_cash[c], units)

        for ev in events_by_day.get(day, ()):
            c = ev.client_id
            if ev.kind == "DEPOSIT":
                amt = round(ev.value * nav_of(c, clean.price), 2)
                if gate.process_flow(c, amt, "DEPOSIT"):
                    flows[c, day] += amt
            elif ev.kind == "WITHDRAWAL":
                pending[c] += round(ev.value * nav_of(c, clean.price), 2)
                if pending_since[c] < 0:
                    pending_since[c] = day
            else:
                gate.update_profile(apply_profile_event(gate.profile(c), ev), ev.kind)
        if day % 21 == 20:
            for c in range(C):
                interest = round(gate.ledger.cash(c) * ((1 + daily_rate) ** 21 - 1), 2)
                if interest > 0 and gate.process_flow(c, interest, "INTEREST"):
                    pass  # interest is return, not an external flow
        pay_withdrawals(day)

        for k in range(C):
            c = (day + k) % C
            prof = gate.profile(c)
            orders = pm.plan(day, prof, gate.ledger.holdings(c), gate.ledger.cash(c), clean, view, pending[c])
            orders.sort(key=lambda o: 0 if o.side == Side.SELL else 1)
            for o in orders:
                pm_orders["proposed"] += 1
                if not gate.pre_trade(o, clean).approved:
                    pm_orders["blocked"] += 1
                    continue
                f = ex.execute(o)
                if f is None:
                    gate.cancel(o, "limit_not_reached")
                    pm_orders["unfilled"] += 1
                    continue
                if gate.commit(o, f, clean).approved:
                    pm_orders["filled"] += 1
                else:
                    pm_orders["blocked_commit"] += 1

        if rogue is not None and rng_rogue.random() < cfg.rogue_rate:
            for _ in range(3):
                rogue.attack(day, gate, clean, ex)

        pay_withdrawals(day)

        for c in range(C):
            h, cash = gate.ledger.holdings(c), gate.ledger.cash(c)
            nav[c, day] = cash + float((h * clean.price).sum())
            prof = gate.profile(c)
            if portfolio_limit_violations(prof, universe, h, clean.price, cash):
                exceed_days[c] += 1
                streak[c] += 1
                max_streak[c] = max(max_streak[c], streak[c])
            else:
                streak[c] = 0
            locked = np.array([t in prof.restricted_tickers for t in universe.tickers])
            if ((h > 0) & ~eligible_mask(prof, universe, cfg) & ~locked).any():
                inelig_days[c] += 1
        lat.append((time.perf_counter() - td) * 1e3)

    return RunResult(cfg=cfg, universe=universe, paths=paths, book=book, gate=gate, audit=audit,
                     nav=nav, flows=flows, clean_prices=clean_px, fresh=fresh_m,
                     exceed_days=exceed_days, max_exceed_streak=max_streak, ineligible_days=inelig_days,
                     withdrawal_wait=waits, pm_triggers=dict(pm.trigger_counts), pm_orders=pm_orders,
                     rogue=rogue, data_rejections=dict(mda.rejections), feed_faults=dict(feed.faults_injected),
                     runtime_s=time.perf_counter() - t0, day_latency_ms=lat)
