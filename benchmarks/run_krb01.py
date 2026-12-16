"""Reduced KRB-01 Benchmark (4 families x 10 deterministic sequences) for A0.

A1 (incremental/DRed/semi-naive) is explicitly marked SKIPPED per MVP priority.
"""
from __future__ import annotations

import json
import resource
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from agent.orchestrator import FinancialAgent
from contracts.types import HornRule, Polarity, Role, SignedAtom, TrustedSession
from finance.dataset import build_synthetic_dataset, default_horn_rules
from knowledge.horn_closure import compute_horn_closure
from reference.independent_ref import independent_support_states
from storage.sqlite_store import SQLiteKnowledgeStore


def _sess(owner_id: str = "owner_ana") -> TrustedSession:
    return TrustedSession(
        owner_id=owner_id,
        role=Role.OWNER,
        auth_epoch=1,
        allowed_actions=frozenset({"QUERY", "ASSERT", "RETRACT", "CORRECT", "SET_RULES", "REVOKE"}),
        session_id="sess_krb01",
    )


def _run_sequence(family: str, seq_idx: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix=f"krb01_{family}_{seq_idx}_") as tmp:
        db_path = Path(tmp) / "krb01.sqlite3"
        store = SQLiteKnowledgeStore(db_path)
        sess = _sess("owner_ana")
        txs, budgets = build_synthetic_dataset()

        t_wall_0 = time.perf_counter()
        t_cpu_0 = time.process_time()
        ver_ms_total = 0.0
        discrepancies = 0
        ops = 0

        if family == "F1_LINEAR_CHAIN":
            depth = 4 + (seq_idx % 5)
            atoms = [SignedAtom(f"p_{i}", (f"s{seq_idx}",), Polarity.POS) for i in range(depth)]
            rules = tuple(
                HornRule(f"r_{i}", (atoms[i],), atoms[i + 1], "v1")
                for i in range(depth - 1)
            )
            store.set_rules(f"rset_{seq_idx}", "owner_ana", rules, "v1", sess)
            store.assert_atom(f"a0_{seq_idx}", "owner_ana", atoms[0], "bench", sess)
            ops += 2
            snap = store.read_snapshot("owner_ana", sess)
            c = compute_horn_closure(snap.base_atoms, snap.rules)
            tv0 = time.perf_counter()
            ref = independent_support_states(snap.base_atoms, snap.rules)
            ver_ms_total += (time.perf_counter() - tv0) * 1000.0
            if c.support_states != ref:
                discrepancies += 1
            store.retract_atom(f"ret0_{seq_idx}", "owner_ana", atoms[0], "bench", sess)
            ops += 1
            snap2 = store.read_snapshot("owner_ana", sess)
            c2 = compute_horn_closure(snap2.base_atoms, snap2.rules)
            tv0 = time.perf_counter()
            ref2 = independent_support_states(snap2.base_atoms, snap2.rules)
            ver_ms_total += (time.perf_counter() - tv0) * 1000.0
            if c2.support_states != ref2:
                discrepancies += 1

        elif family == "F2_CYCLIC_SUPPORT":
            k = 3 + (seq_idx % 4)
            nodes = [SignedAtom(f"c_{i}", (f"s{seq_idx}",), Polarity.POS) for i in range(k)]
            rules = tuple(
                HornRule(f"rc_{i}", (nodes[i],), nodes[(i + 1) % k], "v1")
                for i in range(k)
            )
            store.set_rules(f"rset_{seq_idx}", "owner_ana", rules, "v1", sess)
            store.assert_atom(f"a0_{seq_idx}", "owner_ana", nodes[0], "bench", sess)
            ops += 2
            snap = store.read_snapshot("owner_ana", sess)
            c = compute_horn_closure(snap.base_atoms, snap.rules)
            tv0 = time.perf_counter()
            ref = independent_support_states(snap.base_atoms, snap.rules)
            ver_ms_total += (time.perf_counter() - tv0) * 1000.0
            if c.support_states != ref:
                discrepancies += 1
            store.retract_atom(f"ret0_{seq_idx}", "owner_ana", nodes[0], "bench", sess)
            ops += 1
            snap2 = store.read_snapshot("owner_ana", sess)
            c2 = compute_horn_closure(snap2.base_atoms, snap2.rules)
            tv0 = time.perf_counter()
            ref2 = independent_support_states(snap2.base_atoms, snap2.rules)
            ver_ms_total += (time.perf_counter() - tv0) * 1000.0
            if c2.support_states != ref2:
                discrepancies += 1

        elif family == "F3_CONFLICT_AND_RECOVERY":
            rules = default_horn_rules("v1")
            ev_p = SignedAtom("same_receipt_hash", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS)
            ev_n = SignedAtom("distinct_auth_code", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS)
            ev_u = SignedAtom("user_confirmed_duplicate", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS)
            store.set_rules(f"rset_{seq_idx}", "owner_ana", rules, "v1", sess)
            store.assert_atom(f"ap_{seq_idx}", "owner_ana", ev_p, "bench", sess)
            store.assert_atom(f"an_{seq_idx}", "owner_ana", ev_n, "bench", sess)
            ops += 3
            snap = store.read_snapshot("owner_ana", sess)
            c = compute_horn_closure(snap.base_atoms, snap.rules)
            tv0 = time.perf_counter()
            ref = independent_support_states(snap.base_atoms, snap.rules)
            ver_ms_total += (time.perf_counter() - tv0) * 1000.0
            if c.support_states != ref:
                discrepancies += 1
            store.correct_atom(f"cor_{seq_idx}", "owner_ana", ev_n, ev_u, "bench_fix", sess)
            ops += 1
            snap2 = store.read_snapshot("owner_ana", sess)
            c2 = compute_horn_closure(snap2.base_atoms, snap2.rules)
            tv0 = time.perf_counter()
            ref2 = independent_support_states(snap2.base_atoms, snap2.rules)
            ver_ms_total += (time.perf_counter() - tv0) * 1000.0
            if c2.support_states != ref2:
                discrepancies += 1

        elif family == "F4_END_TO_END_FINANCE":
            store.set_rules(f"rset_{seq_idx}", "owner_ana", default_horn_rules("v1"), "v1", sess)
            agent = FinancialAgent(store, txs, budgets)
            r1 = agent.handle_query("¿Cuánto gasté en alimentación este mes?", sess)
            ev_p = SignedAtom("same_receipt_hash", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS)
            store.assert_atom(f"ap_{seq_idx}", "owner_ana", ev_p, "bench", sess)
            r2 = agent.handle_query("¿Cuánto gasté en alimentación este mes?", sess)
            ops += 4
            if r1["possible_amounts_cents"] != [10000, 20000] or r2["exact_amount_cents"] != 10000:
                discrepancies += 1

        wall_ms = (time.perf_counter() - t_wall_0) * 1000.0
        cpu_ms = (time.process_time() - t_cpu_0) * 1000.0
        fp = store.db_footprint_bytes()

        return {
            "family": family,
            "seq_idx": seq_idx,
            "ops": ops,
            "wall_ms": round(wall_ms, 3),
            "cpu_ms": round(cpu_ms, 3),
            "verification_ms": round(ver_ms_total, 4),
            "db_total_bytes": fp["total_bytes"],
            "discrepancies": discrepancies,
        }


def run_krb01(output_path: Path) -> dict[str, Any]:
    families = [
        "F1_LINEAR_CHAIN",
        "F2_CYCLIC_SUPPORT",
        "F3_CONFLICT_AND_RECOVERY",
        "F4_END_TO_END_FINANCE",
    ]
    all_runs: list[dict[str, Any]] = []
    per_family: dict[str, Any] = {}

    for fam in families:
        fam_runs = [_run_sequence(fam, i) for i in range(10)]
        all_runs.extend(fam_runs)
        walls = [r["wall_ms"] for r in fam_runs]
        cpus = [r["cpu_ms"] for r in fam_runs]
        vers = [r["verification_ms"] for r in fam_runs]
        dbs = [r["db_total_bytes"] for r in fam_runs]
        per_family[fam] = {
            "sequences": len(fam_runs),
            "discrepancies": sum(r["discrepancies"] for r in fam_runs),
            "median_wall_ms": round(statistics.median(walls), 3),
            "p95_wall_ms": round(sorted(walls)[int(0.95 * (len(walls) - 1))], 3),
            "median_cpu_ms": round(statistics.median(cpus), 3),
            "median_verification_ms": round(statistics.median(vers), 4),
            "max_db_total_bytes": max(dbs),
        }

    rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    summary = {
        "benchmark": "KRB-01 Reduced",
        "architecture_evaluated": "A0 (SQLite + Full Positive Horn Closure + Independent Reference)",
        "a1_status": "SKIPPED (optional per MVP priority for Tuesday academic demo)",
        "total_families": len(families),
        "total_sequences": len(all_runs),
        "total_discrepancies": sum(r["discrepancies"] for r in all_runs),
        "peak_rss_kib": rss_kb,
        "per_family": per_family,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


if __name__ == "__main__":
    out = LAB_ROOT / "results" / "krb01_results.json"
    res = run_krb01(out)
    print(json.dumps(res, indent=2, ensure_ascii=False))
