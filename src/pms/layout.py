"""Per-client account layout (results/accounts_layout.json).

A flat, reviewer-friendly view of the run keyed by client id ("CLIENT-001" ...). Money is written as a
string with exactly six decimals so it survives JSON round-trips without float noise.
"""
from __future__ import annotations

import numpy as np

TRADING_DAYS_PER_MONTH = 21  # 504 trading days == 24 months


def client_key(client_id: int) -> str:
    return f"CLIENT-{client_id + 1:03d}"


def money(x: float) -> str:
    return f"{float(x):.6f}"


def build_accounts_layout(res, breaches: int) -> dict:
    """Build the layout from a finished RunResult. `breaches` is the independent-audit breach count."""
    book = res.book
    C, D = res.nav.shape
    keys = [client_key(c) for c in range(C)]
    initial = book.initial_cash + book.legacy_value.sum(axis=1)   # cash + transferred-in positions
    final = res.nav[:, -1]
    net_flows = res.flows.sum(axis=1)

    def per_client(values) -> dict:
        return {k: money(v) for k, v in zip(keys, values)}

    return {
        "account_count": int(C),
        "simulation_months": int(round(D / TRADING_DAYS_PER_MONTH)),
        "trading_days": int(D),
        "seed": int(res.cfg.seed),
        "initial_values": per_client(initial),
        "final_values": per_client(final),
        "net_external_flows": per_client(net_flows),
        "risk_scores": {k: int(book.profiles[c].risk_score) for c, k in enumerate(keys)},
        "total_initial_value": money(float(np.sum(initial))),
        "total_final_value": money(float(np.sum(final))),
        "compliance_breaches": int(breaches),
    }
