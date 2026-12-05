"""Command line entry point.

    python -m pms.cli run    [--seed N] [--clients N] [--days N] [--fault-rate F] [--rogue-rate F] [--mode M]
    python -m pms.cli bench  [--seeds 7,11,23,42,99]
"""
from __future__ import annotations

import argparse
import json
import os
import time

import numpy as np

from .config import SimConfig
from .layout import build_accounts_layout
from .metrics import summarize
from .orchestrator import run_simulation
from .verify import verify_run

OUT = "results"


def _run(cfg: SimConfig) -> tuple[dict, object]:
    res = run_simulation(cfg)
    t = time.perf_counter()
    v = verify_run(res.audit.raw(), res.clean_prices, res.fresh, res.universe, cfg, res.gate.ledger)
    s = summarize(res, v)
    s["runtime"]["verify_seconds"] = time.perf_counter() - t
    s["verification"] = v
    return s, res


def _print_run(s: dict) -> None:
    c, p, r = s["compliance"], s["performance"], s["runtime"]
    print(f"  clients={s['config']['clients']} days={s['config']['days']} instruments={s['config']['instruments']}"
          f" mode={s['config']['mode']} faults={s['config']['feed_fault_rate']} rogue={s['config']['rogue_rate']}")
    print(f"  COMPLIANCE  breaches(independent audit)={c['breaches_independent_audit']}"
          f"  chain_intact={c['audit_chain_intact']}  ledger_parity={c['ledger_replay_parity']}"
          f"  fills_audited={c['fills_audited']}")
    print(f"              pm orders={c['pm_orders']}  blocks_by_origin={c['blocks_by_origin']}"
          f"  direct-ledger-writes refused={c['unauthorised_ledger_writes_refused']}")
    print(f"              passive exceedance client-days={c['passive_exceedance_client_days']}"
          f" (max streak {c['max_passive_exceedance_streak_days']}d), withdrawals paid={c['withdrawals_paid']}"
          f" (max wait {c['max_withdrawal_wait_days']}d)")
    print(f"  PERFORMANCE median Sharpe={p['median_sharpe']:.2f}  mean CAGR={p['mean_cagr']:.2%}"
          f"  median vol={p['median_vol']:.2%}  median MDD={p['median_max_drawdown']:.2%}"
          f"  worst MDD={p['worst_max_drawdown']:.2%}  turnover={p['annual_turnover']:.2f}x/yr"
          f"  costs={p['cost_bps_per_year']:.1f}bp/yr")
    print(f"  RUNTIME     sim={r['seconds']:.2f}s  verify={r['verify_seconds']:.2f}s"
          f"  day p50={r['day_p50_ms']:.1f}ms p99={r['day_p99_ms']:.1f}ms"
          f"  throughput={r['client_days_per_s']:.0f} client-days/s")
    if s.get("rogue"):
        print(f"  ADVERSARY   rogue attempts={s['rogue']['attempts']}"
              f" non-compliant trades that got through={s['rogue']['succeeded_non_compliant']}")


def cmd_run(a) -> int:
    os.makedirs(OUT, exist_ok=True)
    cfg = SimConfig(seed=a.seed, n_clients=a.clients, n_days=a.days, feed_fault_rate=a.fault_rate,
                    rogue_rate=a.rogue_rate, mode=a.mode)
    print(f"[pms] simulating {cfg.n_clients} accounts x {cfg.n_days} trading days (seed {cfg.seed})")
    s, res = _run(cfg)
    _print_run(s)
    with open(os.path.join(OUT, "summary.json"), "w") as f:
        json.dump(s, f, indent=2, default=str)
    res.audit.write_jsonl(os.path.join(OUT, "audit_log.jsonl"))
    np.savez_compressed(os.path.join(OUT, "nav.npz"), nav=res.nav, flows=res.flows)
    with open(os.path.join(OUT, "accounts_layout.json"), "w") as f:
        json.dump(build_accounts_layout(res, s["compliance"]["breaches_independent_audit"]), f, indent=4)
    print(f"[pms] wrote {OUT}/summary.json, {OUT}/accounts_layout.json,"
          f" {OUT}/audit_log.jsonl ({len(res.audit)} hash-chained entries)")
    ok = s["compliance"]["breaches_independent_audit"] == 0 and s["compliance"]["audit_chain_intact"] \
        and s["compliance"]["ledger_replay_parity"]
    print("[pms] RESULT:", "PASS - zero compliance breaches" if ok else "FAIL")
    return 0 if ok else 1


def cmd_bench(a) -> int:
    os.makedirs(OUT, exist_ok=True)
    seeds = [int(x) for x in a.seeds.split(",")]
    scenarios = {
        "baseline_static": dict(mode="static"),
        "adaptive": dict(mode="adaptive"),
        "adaptive_stress": dict(mode="adaptive", feed_fault_rate=0.02, rogue_rate=0.3),
    }
    rows = []
    for name, kw in scenarios.items():
        for seed in seeds:
            s, _ = _run(SimConfig(seed=seed, **kw))
            c, p, r = s["compliance"], s["performance"], s["runtime"]
            rows.append({"scenario": name, "seed": seed, "breaches": c["breaches_independent_audit"],
                         "chain": c["audit_chain_intact"], "parity": c["ledger_replay_parity"],
                         "fills": c["fills_audited"], "pm_block_rate": c["pm_block_rate"],
                         "rogue_attempts": (s["rogue"] or {}).get("attempts", 0),
                         "sharpe": p["median_sharpe"], "cagr": p["mean_cagr"], "vol": p["median_vol"],
                         "abs_vol_err": p["median_abs_vol_error"], "mdd_median": p["median_max_drawdown"],
                         "mdd_worst": p["worst_max_drawdown"], "turnover": p["annual_turnover"],
                         "cost_bp": p["cost_bps_per_year"], "sim_s": r["seconds"], "p99_ms": r["day_p99_ms"],
                         "crisis_days": s["market"]["regime_days"]["crisis"],
                         "stress_days": s["market"]["regime_days"]["stress"]})
            print(f"  {name:16s} seed={seed:3d} breaches={rows[-1]['breaches']} sharpe={rows[-1]['sharpe']:.2f}"
                  f" mdd_worst={rows[-1]['mdd_worst']:.2%} sim={rows[-1]['sim_s']:.1f}s")
    with open(os.path.join(OUT, "benchmark_runs.json"), "w") as f:
        json.dump(rows, f, indent=2)
    lines = ["| scenario | runs | total breaches | median Sharpe | mean CAGR | median vol | median MDD | worst MDD"
             " | turnover x/yr | cost bp/yr | PM block rate | rogue attempts | sim s (mean) | day p99 ms |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name in scenarios:
        rs = [x for x in rows if x["scenario"] == name]
        m = lambda k: float(np.mean([x[k] for x in rs]))  # noqa: E731
        lines.append(f"| {name} | {len(rs)} | {sum(x['breaches'] for x in rs)} | {m('sharpe'):.2f} | {m('cagr'):.2%}"
                     f" | {m('vol'):.2%} | {m('mdd_median'):.2%} | {min(x['mdd_worst'] for x in rs):.2%}"
                     f" | {m('turnover'):.2f} | {m('cost_bp'):.1f} | {m('pm_block_rate'):.2%}"
                     f" | {sum(x['rogue_attempts'] for x in rs)} | {m('sim_s'):.1f} | {m('p99_ms'):.1f} |")
    lines.append("")
    lines.append("Per-seed paired comparison (adaptive minus static), seeds " + a.seeds + ":")
    lines.append("")
    lines.append("| seed | stress+crisis days | dSharpe | dMedianMDD | dWorstMDD |")
    lines.append("|---|---|---|---|---|")
    for seed in seeds:
        st = next(x for x in rows if x["scenario"] == "baseline_static" and x["seed"] == seed)
        ad = next(x for x in rows if x["scenario"] == "adaptive" and x["seed"] == seed)
        lines.append(f"| {seed} | {ad['stress_days'] + ad['crisis_days']} | {ad['sharpe'] - st['sharpe']:+.2f}"
                     f" | {ad['mdd_median'] - st['mdd_median']:+.2%} | {ad['mdd_worst'] - st['mdd_worst']:+.2%} |")
    table = "\n".join(lines)
    with open(os.path.join(OUT, "benchmark.md"), "w") as f:
        f.write(table + "\n")
    print(table)
    total = sum(x["breaches"] for x in rows)
    print("[pms] BENCH RESULT:", "PASS - zero breaches across all runs" if total == 0 else f"FAIL ({total})")
    return 0 if total == 0 else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pms")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--seed", type=int, default=7)
    r.add_argument("--clients", type=int, default=50)
    r.add_argument("--days", type=int, default=504)
    r.add_argument("--fault-rate", type=float, default=0.01)
    r.add_argument("--rogue-rate", type=float, default=0.2)
    r.add_argument("--mode", choices=["adaptive", "static"], default="adaptive")
    b = sub.add_parser("bench")
    b.add_argument("--seeds", default="7,11,23,42,99")
    a = ap.parse_args(argv)
    return cmd_run(a) if a.cmd == "run" else cmd_bench(a)


if __name__ == "__main__":
    raise SystemExit(main())
