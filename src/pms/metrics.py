"""Performance and risk analytics (flow-adjusted, time-weighted)."""
from __future__ import annotations

import numpy as np

from .orchestrator import RunResult

ANN = 252


def twr_returns(nav: np.ndarray, flows: np.ndarray) -> np.ndarray:
    """Daily time-weighted returns; flows are booked before the close of their day."""
    prev = nav[:, :-1]
    r = (nav[:, 1:] - flows[:, 1:]) / np.where(prev > 0, prev, np.nan) - 1.0
    return np.nan_to_num(r)


def client_stats(res: RunResult) -> dict[str, np.ndarray]:
    r = twr_returns(res.nav, res.flows)
    rf = (1 + res.cfg.cash_rate) ** (1 / ANN) - 1
    mu = r.mean(axis=1) * ANN
    vol = r.std(axis=1, ddof=1) * np.sqrt(ANN)
    sharpe = (r.mean(axis=1) - rf) / np.maximum(r.std(axis=1, ddof=1), 1e-12) * np.sqrt(ANN)
    wealth = np.cumprod(1 + r, axis=1)
    peak = np.maximum.accumulate(wealth, axis=1)
    mdd = (wealth / peak - 1).min(axis=1)
    cagr = wealth[:, -1] ** (ANN / r.shape[1]) - 1
    target = np.array([res.gate.profile(c).target_vol for c in range(res.cfg.n_clients)])
    return {"ann_return": mu, "cagr": cagr, "vol": vol, "sharpe": sharpe, "max_drawdown": mdd,
            "target_vol": target, "vol_error": vol - target}


def trading_costs(res: RunResult) -> tuple[float, float]:
    fees = 0.0
    traded = 0.0
    for e in res.audit.entries():
        if e["kind"] == "FILL":
            fees += e["fee"]
            traded += e["order"]["qty"] * e["price"]
    return fees, traded


def summarize(res: RunResult, verification: dict) -> dict:
    s = client_stats(res)
    fees, traded = trading_costs(res)
    avg_nav = float(res.nav.mean(axis=1).sum())
    years = res.cfg.n_days / ANN
    g = res.gate
    pm = res.pm_orders
    rogue = None
    if res.rogue is not None:
        rogue = {"attempts": sum(res.rogue.attempts.values()),
                 "succeeded_non_compliant": verification["breaches"],
                 "gate_approved_benign_rogue_actions": sum(res.rogue.succeeded.values()),
                 "by_attack": res.rogue.attempts}
    lat = np.array(res.day_latency_ms)
    return {
        "config": {"seed": res.cfg.seed, "clients": res.cfg.n_clients, "days": res.cfg.n_days,
                   "instruments": res.universe.n, "mode": res.cfg.mode,
                   "feed_fault_rate": res.cfg.feed_fault_rate, "rogue_rate": res.cfg.rogue_rate},
        "compliance": {
            "breaches_independent_audit": verification["breaches"],
            "audit_chain_intact": verification["chain_ok"],
            "ledger_replay_parity": verification["ledger_parity"],
            "fills_audited": verification["fills_checked"],
            "audit_entries": len(res.audit),
            "audit_head": res.audit.head,
            "pm_orders": dict(pm),
            "pm_block_rate": pm["blocked"] / max(pm["proposed"], 1),
            "blocks_by_rule": dict(g.block_reasons.most_common()),
            "blocks_by_origin": dict(g.block_by_origin),
            "unauthorised_ledger_writes_refused": g.ledger.refused_writes,
            "passive_exceedance_client_days": int(res.exceed_days.sum()),
            "max_passive_exceedance_streak_days": int(res.max_exceed_streak.max()),
            "ineligible_holding_client_days": int(res.ineligible_days.sum()),
            "withdrawals_paid": len(res.withdrawal_wait),
            "max_withdrawal_wait_days": int(max(res.withdrawal_wait, default=0)),
        },
        "performance": {
            "median_sharpe": float(np.median(s["sharpe"])),
            "mean_cagr": float(s["cagr"].mean()),
            "median_vol": float(np.median(s["vol"])),
            "median_abs_vol_error": float(np.median(np.abs(s["vol_error"]))),
            "worst_max_drawdown": float(s["max_drawdown"].min()),
            "median_max_drawdown": float(np.median(s["max_drawdown"])),
            "annual_turnover": traded / max(avg_nav, 1e-9) / years,
            "cost_bps_per_year": fees / max(avg_nav, 1e-9) / years * 1e4,
            "by_risk_score": _by_risk(res, s),
        },
        "market": {"regime_days": {n: int((res.paths.regimes[res.paths.warmup:] == k).sum())
                                   for k, n in enumerate(("calm", "normal", "stress", "crisis"))},
                   "feed_faults_injected": res.feed_faults, "data_rejections": res.data_rejections},
        "runtime": {"seconds": res.runtime_s, "day_p50_ms": float(np.percentile(lat, 50)),
                    "day_p99_ms": float(np.percentile(lat, 99)),
                    "client_days_per_s": res.cfg.n_clients * res.cfg.n_days / res.runtime_s},
        "rogue": rogue,
    }


def _by_risk(res: RunResult, s: dict) -> dict:
    out = {}
    scores = np.array([res.gate.profile(c).risk_score for c in range(res.cfg.n_clients)])
    for k in range(1, 6):
        m = scores == k
        if m.any():
            out[str(k)] = {"n": int(m.sum()), "target_vol": float(s["target_vol"][m].mean()),
                           "realised_vol": float(s["vol"][m].mean()),
                           "sharpe": float(s["sharpe"][m].mean()),
                           "max_dd": float(s["max_drawdown"][m].mean())}
    return out
