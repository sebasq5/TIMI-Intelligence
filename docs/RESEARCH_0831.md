# FINEX Research 08.3.1 — Final Technical Summary

## Architecture & Reuse
- **Implemented**: Architecture `A0` in `/home/sebas/finex_knowledge_lab_0831/`.
- **Reused stdlib/components**: Python 3.13.5 stdlib (`sqlite3`, `dataclasses`, `enum`, `json`, `hashlib`, `datetime`, `subprocess`, `signal`, `unittest`, `tempfile`, `resource`, `unicodedata`, `re`, `statistics`) — PSF License. No external dependencies installed, no network calls, no LLMs.
- **Preservation**: All 9 prior research laboratories (`MANIFEST.sha256` verified `OK` read-only) and `/home/sebas/FINEX-AI` (`pilot/7a-controlled` at `9de321d`) remain untouched.

## Gate Status
| Gate | Status | Evidence |
|---|---|---|
| `G1` Closed Contracts | PASS | `TestContracts` (3/3): strict cents, ISO dates, half-open intervals, strict JSON |
| `G2` Horn Closure & Independent Ref | PASS | `TestHornClosureAndReference` (3/3) + KRB-01 (0/40 discrepancies) |
| `G3` Independent Pre-Publish Verifier | PASS | Certificate mutation tests + mid-flight revocation block |
| `G4` SQLite Transactional Persistence & Recovery | PASS | Pre-commit crash rollback, post-commit reopen, backup, stale-restore guard |
| `G5` Retraction, Cycles, Conflict, Rule Version | PASS | Alternative support, unfounded cycle removal, `BOTH` without explosion, `v1->v2` |
| `G6` Owner Isolation & Auth Gate | PASS | Cross-owner denied, GUEST write denied, external auth gate |
| `G7` Resource Bounds & Supervisor | PARTIAL | External `os.killpg` timeout (150ms under 10ms) & byte caps PASS; no OS cgroups/disk quotas |
| `G8` Financial Demo Semantics | PASS | `{10000, 20000}` -> `{10000}` -> `{10000, 20000}` -> `MODEL_INCONSISTENT` |
| `G9` Reduced KRB-01 Benchmark | PASS | 4 families x 10 sequences = 40 runs, 0 discrepancies (A1 explicitly SKIPPED) |
| `G10` Reproducibility & Audit ZIP | PASS | `MANIFEST.sha256` verified + `FINEX_KNOWLEDGE_0831_Audit.zip` verified |
| `S1` Defensive Prompt/Tool/Doc Injection | PASS | 9/9 attack vectors DENIED + 3/3 benign controls PASS |
| `S2` Secret/Cross-Owner/Path/SQLi Protection | PASS | Decoy secret never leaked, SQLi blocked, path traversal blocked |
| `S3` Revocation & Stale Restore Security | PASS | Concurrent revocation blocked before publish; stale backup restore refused |
