# KRB-01 Reduced Benchmark Protocol

- **Script**: `benchmarks/run_krb01.py`
- **Architecture Evaluated**: `A0` (SQLite + full positive Horn closure + independent reference).
- **Architecture A1**: Explicitly `SKIPPED` (optional per MVP priority).
- **Families (4 x 10 deterministic sequences = 40 sequences)**:
  1. `F1_LINEAR_CHAIN`: Assert/retract linear Horn chains of depth 4–8.
  2. `F2_CYCLIC_SUPPORT`: Positive cycles of length 3–6 with base assertion and retraction.
  3. `F3_CONFLICT_AND_RECOVERY`: Simultaneous `POS`+`NEG` support (`BOTH`) followed by atomic `CORRECT`.
  4. `F4_END_TO_END_FINANCE`: Full SQLite + Horn closure + exact cent calculation + independent verifier.
- **Metrics**: Median & p95 wall time (ms), median CPU time (ms), independent verification time (ms), max DB+WAL bytes, peak process RSS (KiB), and total discrepancies against independent reference.
