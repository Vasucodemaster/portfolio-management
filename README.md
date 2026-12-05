# Autonomous Portfolio Management System (Yubi Challenge, Problem 5)

A multi-agent system that manages **50 distinct client accounts over a simulated two-year horizon
(504 trading days)** with **zero compliance breaches and zero unsuitable trades**. The guarantee
doesn't depend on the trading agents behaving well: every ledger write goes through an independent
compliance gate, and a separate auditor re-checks every trade afterwards.

## One-command run

```bash
make run          # creates .venv, installs pinned deps, runs 92 tests, then the 50 x 504-day simulation
```

It takes about 25 s on a laptop (well under the 3-minute limit) and exits non-zero if any breach is
found. With Docker:

```bash
docker build -t yubi-pms . && docker run --rm yubi-pms
```

Other targets: `make test`, `make sim`, `make bench` (5 unseen seeds x 3 scenarios, about 1 min).
CLI options: `PYTHONPATH=src python -m pms.cli run --seed 42 --clients 50 --days 504 --fault-rate 0.02 --rogue-rate 0.5 --mode adaptive`.

Outputs go to `results/`: `summary.json` (all metrics), `audit_log.jsonl` (hash-chained decision log),
`nav.npz`, and from `make bench`, `benchmark.md` and `benchmark_runs.json`.

## Dashboard (React + Python backend)

A web dashboard over the simulation and the 50 portfolios. The backend is `src/pms/server.py`
(Python standard library only, no new dependencies); the frontend is a React app in `dashboard/`,
shipped prebuilt in `dashboard/dist`, so **Node is not needed just to view it**.

On Ubuntu, from the repository root:

```bash
make run          # once: tests + simulation, writes results/
make dashboard    # starts the backend on http://127.0.0.1:8000 and serves the dashboard there
```

Open http://127.0.0.1:8000 in a browser. Use `make dashboard PORT=8080` for another port. To work
on the React code with hot reload (needs Node 20.19+ and npm, e.g. `sudo apt install nodejs npm` or nvm):

```bash
make dashboard            # terminal 1: backend on :8000
make dashboard-dev        # terminal 2: Vite on http://localhost:5173, proxies /api to :8000
make dashboard-build      # rebuild dashboard/dist after changing the React code
```

What it shows (light and dark themes, CSV export on tables): compliance status (breaches, hash chain re-verified on load, ledger parity, rogue
attacks stopped), aggregate AUM and growth bands, risk-profile table, a sortable and filterable table of
all accounts, a per-account page (mandate, NAV chart, holdings replayed from the audit log, compliance
events), blocked orders by rule and origin, and the audit log. **Run new simulation** (top right) starts a
fresh run in the backend with your seed, account count, days, bad-data and rogue rates; the dashboard
switches to it when it finishes. API runs stay in memory and never overwrite `results/`.

API (JSON): `GET /api/summary`, `/api/accounts`, `/api/accounts/CLIENT-001`, `/api/orders/blocked?origin=rogue&rule=R05_SUITABILITY_RISK_RATING`,
`/api/audit`, `/api/simulate` (status), and `POST /api/simulate` with
`{"seed":7,"clients":50,"days":504,"fault_rate":0.01,"rogue_rate":0.2,"mode":"adaptive"}`.

## Architecture and daily flow

```
             MarketFeed (vendor: may be stale / NaN / fat-finger)
                  |
          MarketDataAgent ── validates, quarantines jumps, keeps last-good price
                  |
           ResearchAgent ── EWMA covariance (shrunk), momentum signal, risk-off regime gauge
                  |
 client events ──>|  (deposits, withdrawals, risk-profile change, insider listing, ESG switch, KYC renewal)
                  v
   PortfolioManager (one per account): monitor triggers -> ConstructionAgent targets -> proposed orders
                  |  proposes only; it holds no write access
                  v
   ComplianceGate.pre_trade  (13 rule families, evaluated at worst-case limit price)
                  |  approved -> exact order recorded, ADV capacity reserved
   ExecutionAgent (fills against the TRUE market; spread + sqrt impact; no fill if beyond limit)
                  |
   ComplianceGate.commit     (order must match the approval exactly; every rule re-run on the
                  |           live ledger at the actual fill price; then a single-use HMAC capability)
                  v
   Ledger (reads open; writes need the capability)  ──>  AuditLog (SHA-256 hash chain)
                                                              |
                                        Independent verifier replays the log after the run
```

A `RogueAgent` can be switched on (`--rogue-rate`). It fires 16 attack types: restricted, unsuitable
and oversized orders, NaN, off-market or stale prices, duplicate IDs, tampering after approval,
replayed approvals, forged fills, direct ledger writes, and overdrafts. **None gets through.**

## Code map

| Path | Responsibility |
|---|---|
| `src/pms/market.py` | Seeded 4-regime (calm/normal/stress/crisis) multi-factor market: equities, sovereign/IG/HY bonds with a mean-reverting rate factor, gold, REIT, EM, a 2x leveraged product. Fault-injecting feed. |
| `src/pms/clients.py` | 50 seeded mandates: risk score 1-5, horizon, sophistication, position/sector/growth caps, cash reserve, ESG exclusions, insider lists, KYC expiry, a legacy transfer-in portfolio, lifecycle events. |
| `src/pms/agents/` | `market_data`, `research`, `construction` (vol-targeted, signal-tilted, water-filled caps), `manager` (monitoring and rebalancing), `execution`, `rogue`. |
| `src/pms/compliance/` | `rules.py` (pure rule engine), `gate.py` (two-phase gate), `ledger.py` (capability-guarded book). |
| `src/pms/audit.py` | Append-only hash-chained log. |
| `src/pms/verify.py` | Independent N-version auditor: replays the log and re-checks each fill with its own code. |
| `src/pms/dashboard_data.py`, `src/pms/server.py` | Dashboard backend: rebuilds holdings by replaying the audit log, re-verifies the hash chain, serves the JSON API and the built React app. |
| `dashboard/` | React + Vite dashboard (source in `src/`, prebuilt in `dist/`). |
| `src/pms/metrics.py` | Flow-adjusted TWR, Sharpe, drawdown, vol-target error, turnover, costs. |
| `tests/` | 92 tests (incl. dashboard API): per-rule unit tests, attack tests, full-horizon invariants, unseen seeds, policy-change drills. |

## Hard rules enforced by the gate

R01 order integrity and unique IDs · R02 no buys after KYC expiry · R03 insider/restricted list (no buys
or sells) · R04 ESG and sector exclusions · R05 suitability (instrument risk rating vs client, complex
products only for sophisticated clients, illiquid products only for 3y+ horizons) · R06 no short sales ·
R07 no negative cash, cash reserve after buys · R08 per-instrument cap (sovereigns exempt) · R09
equity-sector cap · R10 growth-asset cap · R11 firm-wide 10% ADV participation · R12 validated fresh
price and limit within ±2% · R13 fill within limit (checked at commit).

**Fail-closed:** a purchase must leave the *whole* account inside every limit, so an account that has
drifted over a limit can only sell until it is back inside. Sells are always risk-reducing and are
allowed unless the name is on the insider list.

## Reproducibility

Everything derives from one seed via `numpy.random.SeedSequence` (separate streams for market, clients,
feed faults and the rogue agent). The same seed gives a byte-identical audit-chain head, and this is
tested. Dependencies are exact-pinned and installed with `--no-deps`. The base image is pinned too.
