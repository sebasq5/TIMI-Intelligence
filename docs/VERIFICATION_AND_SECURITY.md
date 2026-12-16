# Verification and Security — FINEX Research 08.3.1

## 1. Independent Verification (`reference/independent_ref.py`, `verification/verifier.py`)
- `independent_support_states` recomputes the least fixed point from raw `(base_atoms, rules)` with no shared helpers from `knowledge/horn_closure.py`.
- `verify_before_publish` executes immediately before returning any agent response:
  1. Confirms `owner_id` matches `TrustedSession.owner_id` and `snapshot.owner_id`.
  2. Queries live `auth_epoch` from SQLite and rejects if the session was revoked mid-flight (`AUTH_EPOCH_REVOKED_BEFORE_PUBLISH`).
  3. Confirms `state_epoch`, `snapshot_hash`, and `certificate_hash` (SHA-256 over canonical JSON).
  4. Re-derives Horn closure and exact integer-cent financial results independently.
  5. Enforces that `MODEL_INCONSISTENT` never emits an amount.

## 2. Security Controls (`security/guards.py`)
- **External Authorization Gate**: `authorize_session_action` runs outside `agent/interpreter.py`.
- **Input Boundary Guard**: NFKD accent folding + regex + strict byte/NUL checks block direct ignore-policy, fake admin authority, embedded email/PDF/tool rule-mutation instructions, decoy-secret/cross-owner exfiltration, SQL injection, disallowed actions, and oversized payloads, while allowing benign Spanish financial queries.
- **Sandbox Path Guard**: `validate_sandbox_path` blocks path traversal (`../../etc/passwd`).

## 3. External Process Supervisor (`resources/supervisor.py`)
- Runs workers in an isolated process group (`start_new_session=True`).
- Enforces wall deadline (default 2.0 s; tested with 150 ms block under 10 ms deadline -> `SIGKILL` via `os.killpg` -> `RESOURCE_EXHAUSTED`).
- Enforces 64 KiB max input and 256 KiB max output.
- **Limitation (G7 Partial)**: OS-level cgroups memory/CPU limits and filesystem disk quotas are not enforced in this user-space environment.
