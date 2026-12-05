| scenario | runs | total breaches | median Sharpe | mean CAGR | median vol | median MDD | worst MDD | turnover x/yr | cost bp/yr | PM block rate | rogue attempts | sim s (mean) | day p99 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline_static | 5 | 0 | -0.13 | 1.45% | 4.95% | -7.43% | -33.88% | 0.83 | 4.1 | 2.30% | 0 | 2.4 | 9.9 |
| adaptive | 5 | 0 | 0.04 | 2.24% | 4.55% | -6.40% | -33.69% | 1.68 | 8.4 | 0.79% | 0 | 4.2 | 16.3 |
| adaptive_stress | 5 | 0 | 0.03 | 2.23% | 4.54% | -6.43% | -33.61% | 1.66 | 8.3 | 0.80% | 2092 | 4.6 | 19.7 |

Per-seed paired comparison (adaptive minus static), seeds 7,11,23,42,99:

| seed | stress+crisis days | dSharpe | dMedianMDD | dWorstMDD |
|---|---|---|---|---|
| 7 | 274 | +0.02 | +1.09% | +3.22% |
| 11 | 118 | +0.08 | +0.82% | -4.60% |
| 23 | 56 | +0.05 | -1.23% | -2.27% |
| 42 | 118 | +0.42 | +1.34% | +4.41% |
| 99 | 132 | +0.30 | +3.15% | -3.11% |
