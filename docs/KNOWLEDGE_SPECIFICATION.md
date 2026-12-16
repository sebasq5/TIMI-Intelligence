# Knowledge Specification — FINEX Research 08.3.1 (A0)

## 1. Closed Data Contracts (`contracts/types.py`)
- **Identifiers**: strict `str` matching `^[A-Za-z0-9_.:-]{1,128}$`.
- **Money**: strict integer USD cents (`type(v) is int`, no `bool`, `float`, `NaN`, `Inf`, or string coercion).
- **Dates**: canonical ISO `YYYY-MM-DD`, half-open intervals `[period_start, period_end)` with `period_start < period_end`.
- **JSON**: `loads_strict_json` rejects duplicate keys, non-standard constants (`NaN`, `Infinity`), NUL bytes, oversized payloads (>64 KiB), and unknown fields.
- **Trust Boundary**: `TrustedSession(owner_id, role, auth_epoch, allowed_actions, session_id)` is injected exclusively by the trusted harness, never parsed from free text.

## 2. Positive Horn Closure (`knowledge/horn_closure.py`)
Over a finite universe of `SignedAtom(predicate, args, polarity)` and pure positive Horn rules `P -> h`:
- Least fixed point: `X_0 = B`, `X_{i+1} = X_i U { h | (P -> h) in R, P subseteq X_i }`.
- `SupportState` per base atom `p(a_1, ..., a_k)`:
  - `NONE`: neither `POS` nor `NEG` derived.
  - `POSITIVE_ONLY`: only `POS` derived.
  - `NEGATIVE_ONLY`: only `NEG` derived.
  - `BOTH`: both `POS` and `NEG` derived (conflict represented without logical explosion).
- Retracting a base atom removes unfounded cycles while preserving conclusions backed by alternative support.

## 3. SQLite Persistence Policy (`storage/sqlite_store.py`)
- `PRAGMA foreign_keys = ON`
- `PRAGMA journal_mode = WAL`
- `PRAGMA synchronous = FULL`
- `PRAGMA busy_timeout = 5000`
- Every mutating operation (`ASSERT`, `RETRACT`, `CORRECT`, `SET_RULES`, `REVOKE`) runs inside a single `BEGIN IMMEDIATE ... COMMIT` transaction updating `owner_state`, `events`, and `base_atoms`/`horn_rules`/`revocations` atomically.
- Idempotency: exact `(event_id, owner_id, op_type, payload_hash)` replay is idempotent; conflicting payload on the same `event_id` raises `IdempotencyConflictError`.
- Backup & Stale-Restore Protection: online SQLite `backup()` API plus monotonic external `revocation_watermark.json` preventing stale backups from reactivating revoked `auth_epoch` sessions (`StaleRestoreError`).
