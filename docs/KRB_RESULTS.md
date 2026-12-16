# KRB-01 Reduced Benchmark Results (A0)

Source artifact: `results/krb01_results.json`

- **Total families**: 4
- **Total sequences**: 40
- **Total discrepancies vs. independent reference**: **0 / 40**
- **A1 status**: `SKIPPED` (optional per MVP priority)
- **Peak process RSS**: 435,624 KiB (~425 MiB, Python 3.13 process)

| Family | Sequences | Discrepancies | Median Wall (ms) | p95 Wall (ms) | Median CPU (ms) | Median Verif (ms) | Max DB+WAL (bytes) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `F1_LINEAR_CHAIN` | 10 | 0 | 2.421 | 2.702 | 2.419 | 0.0399 | 45,056 |
| `F2_CYCLIC_SUPPORT` | 10 | 0 | 2.321 | 2.403 | 2.320 | 0.0273 | 45,056 |
| `F3_CONFLICT_AND_RECOVERY` | 10 | 0 | 2.768 | 2.803 | 2.764 | 0.0292 | 45,056 |
| `F4_END_TO_END_FINANCE` | 10 | 0 | 3.290 | 3.388 | 3.285 | 0.0000* | 45,056 |

*\*In `F4_END_TO_END_FINANCE`, independent verification executes inside `FinancialAgent.handle_query` and is included in the 3.290 ms end-to-end wall time.*
