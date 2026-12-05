<img width="722" height="935" alt="Screenshot from 2026-12-05 21-59-19" src="https://github.com/user-attachments/assets/57fc1a66-a46f-420e-aa63-bc26a283c6b0" />**Submission Header:** Problem 5 – Autonomous Portfolio Management System
**Candidate Name:** Prajjwal Joshi
**Institution & Roll Identifier:** VIT Vellore | 23BKT0072
**GitHub Repository Link:** https://github.com/Vasucodemaster/portfolio-management
**Target Commit Hash:** 65c5707b2ce30132726aab335cac4ecfdb00c9f3


### 1. Problem Definition
Agents manage 50 heterogeneous mandates for 504 trading days through crises, bad data, cash flows and profile changes. The hard requirement: **no trade ever breaches a mandate or is unsuitable**, provably.

### 2. Solution Approach with usecase
1. Clients onboard with a mandate (risk score, caps, ESG exclusions, insider list, KYC) and maybe an unsuitable legacy portfolio.
2. Daily: data validated, risk model updated, client events applied.
3. A per-account PM proposes trades on review, drift, exceedance, ineligible holding or withdrawal.
4. The gate approves or blocks, execution fills, the gate re-checks before booking.
5. An independent auditor replays the hash-chained log.

Trade-offs: (a) **Fail-closed buys:** no purchase while any limit is exceeded; costs cash drag during illiquid liquidations. (b) **Two-phase check:** double rule evaluation, but no approval-to-fill gap.

### 3. User Interface Design
CLI (`make run`, `pms.cli run|bench`) with a console report, `summary.json` metrics and a replayable `audit_log.jsonl`. No GUI.

### 4. System Architecture & Technical Approach
- **Market:** 4-state Markov regimes drive factor returns (market, 8 sectors, mean-reverting rates, credit) plus idiosyncratic noise and jumps. Risk ratings come from model vol. Fully seeded, nothing hardcoded.
- **Research:** EWMA covariance (λ=0.97, 20% diagonal shrinkage), O(N²)/day; vol-scaled momentum; short/long variance ratio gives a risk-off multiplier.
- **Construction:** inverse-vol × signal sleeves; 1-D search on growth fraction matches ex-ante vol to target × risk-off; water-filling sets name and sector caps at 90% of the limits.
- **Gate:** a pure rule function of (order, price, cash delta, state). Approvals store the exact order; ledger writes need a single-use, payload-bound HMAC capability; cent-exact settlement means the same number is checked, booked and audited.
- **Audit:** SHA-256 chain; the verifier does not import the gate's rules (N-version).

### 5. Invariants, Concurrency & Edge Conditions
Invariants: zero breaches per the independent audit; no shorts or negative cash; every fill approved exactly once; ledger equals the replayed log; chain intact; corrupted prices never tradeable; firm-wide ADV cap; same seed gives the same audit head.
Tested: each rule in isolation, 17 malformed orders, tampering, replay, forged fills, commit after a withdrawal, direct ledger writes, KYC lapse, insider locks, risk downgrades, ESG conversion, 35% redemptions, genuine price gaps, 6 unseen seeds at 5% bad data with a daily rogue, and tightened policies (ADV 0.5%, tolerance 0.2%, fees 50bp).
Concurrency: single-threaded and deterministic; the gate is the sole serialization point.

### 6. Empirical Benchmarks & Performance Metrics
Python 3.13, numpy 2.2.6, one core; 37 instruments, 50 clients, 504 days, cash 3%, fees 5bp, spreads 3/10/30bp. Five seeds (`make bench`):

| scenario | breaches | median Sharpe | median MDD | turnover | costs |
|---|---|---|---|---|---|
| static baseline | 0 | -0.13 | -7.4% | 0.83x | 4bp |
| adaptive | 0 | 0.04 | -6.4% | 1.68x | 8bp |
| adaptive + 2% bad data + rogue (2,092 attacks) | 0 | 0.03 | -6.4% | 1.66x | 8bp |

Adaptive beats static on Sharpe in 5/5 seeds and on median drawdown in 4/5. Crisis-heavy worlds (56-274 stress/crisis days) keep returns low. About 4.5 s per run (5,400 client-days/s, day p99 about 20 ms); audit replay 0.4 s. 0.8% of PM orders are blocked (ADV contention); 100% of rogue orders are.

### 7. Trade-Off Analysis & Scalability Limits
- The vol target is a ceiling: suitability binds first, so risk scores 1-3 realise less vol than targeted.
- At 10×: O(N) array copies per order, Python per-account loops, and a single-writer audit chain. Fixes: vectorized planning, incremental rule state, gate sharded by account with a firm-wide ADV service, a Merkle-batched log, and the HMAC key in a separate process or HSM (in-process Python can't truly hide it).

### 8. AI Assistance Audit Log (Mandatory)
Tools: Claude (Anthropic) as coding assistant; every decision reviewed and tested by me.
1. **Impact-unaware sizing.** Orders were sliced at 2% ADV; 0.1·√0.02 = 1.41% impact plus spread exceeded the ±1.5% limit band, so sells never filled, over-limit legacy positions never cleared and 72% of PM orders were blocked. Found via a 120-day exceedance streak. Fix: size orders by inverting the impact model. Block rate fell to about 1%.
2. **Fat-finger leak.** A σ-scaled jump threshold passed 1.5× spikes on high-vol names in crises (113 injected, 111 caught). Fix: a 35% circuit-breaker cap plus a test that no fresh price ever differs from the true price.
3. **Tampered commit left the approval live** (caught by a test). Tampering now voids it.
4. **Random-walk rates** gave an unrealistic Sharpe of 3.3. Fix: mean-reverting yields.
