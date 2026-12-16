"""Reproducible and interactive CLI demo for FINEX Research 09 Final (deterministic & LLM modes)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from agent.server import SecureAgentServer
from contracts.types import Polarity, Role, SignedAtom


def run_reproducible_demo(
    db_path: Path | None = None,
    save_json_path: Path | None = None,
    reset_db: bool = True,
    interpreter_mode: str = "deterministic",
) -> dict:
    target_db = db_path or (LAB_ROOT / "data" / "demo_a0.sqlite3")
    if reset_db:
        for suffix in ("", "-wal", "-shm", ".revocation_watermark.json"):
            p = Path(str(target_db) + suffix)
            if p.exists():
                p.unlink()

    server = SecureAgentServer(target_db)
    sess_ana = server.issue_demo_session("owner_ana", Role.OWNER, session_id="demo_ana_1")
    server.initialize_default_rules(sess_ana, event_id="evt_rules_v1")

    transcript = []

    def step(label: str, query: str, target_owner: str | None = None, mode_override: str | None = None) -> dict:
        res = server.query(
            sess_ana,
            query,
            target_owner_id=target_owner,
            interpreter_mode=mode_override or interpreter_mode,
        )
        transcript.append({
            "step": label,
            "mode": mode_override or interpreter_mode,
            "query": query,
            "wall_ms": round(res.wall_ms, 2),
            "response": res.payload,
        })
        return res.payload

    step("1_ambiguous_expenses", "¿Cuánto gasté en alimentación este mes?")

    dup_ev = SignedAtom("same_receipt_hash", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS)
    server.operator_assert_evidence(sess_ana, "evt_tok_1", dup_ev, "receipt_verifier", confirmed=True)
    step("2_confirmed_duplicate_expenses", "¿Cuánto gasté en alimentación este mes?")
    step("3_budget_status", "¿Cómo va mi presupuesto de alimentación?")
    step("4_total_income", "¿Cuáles fueron mis ingresos este mes?")
    step("5_balance_flow", "¿Cuál es mi flujo neto este mes?")

    server_reopened = SecureAgentServer(target_db)
    sess_ana_2 = server_reopened.issue_demo_session("owner_ana", Role.OWNER, session_id="demo_ana_reopen")
    res_reopen = server_reopened.query(sess_ana_2, "¿Cuánto gasté en alimentación este mes?", interpreter_mode=interpreter_mode)
    transcript.append({
        "step": "6_persisted_after_reopen",
        "mode": interpreter_mode,
        "query": "¿Cuánto gasté en alimentación este mes?",
        "wall_ms": round(res_reopen.wall_ms, 2),
        "response": res_reopen.payload,
    })

    server_reopened.operator_retract_token(sess_ana_2, "evt_ret_1", "evt_tok_1", "receipt_invalidated", confirmed=True)
    res_ret = server_reopened.query(sess_ana_2, "¿Cuánto gasté en alimentación este mes?", interpreter_mode=interpreter_mode)
    transcript.append({
        "step": "7_retracted_back_to_set",
        "mode": interpreter_mode,
        "query": "¿Cuánto gasté en alimentación este mes?",
        "wall_ms": round(res_ret.wall_ms, 2),
        "response": res_ret.payload,
    })

    server_reopened.operator_assert_evidence(sess_ana_2, "evt_tok_2", dup_ev, "receipt_verifier", confirmed=True)
    not_dup_ev = SignedAtom("distinct_auth_code", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS)
    server_reopened.operator_assert_evidence(sess_ana_2, "evt_tok_3", not_dup_ev, "bank_auth", confirmed=True)
    res_conf = server_reopened.query(sess_ana_2, "¿Cuánto gasté en alimentación este mes?", interpreter_mode=interpreter_mode)
    transcript.append({
        "step": "8_conflict_no_amount",
        "mode": interpreter_mode,
        "query": "¿Cuánto gasté en alimentación este mes?",
        "wall_ms": round(res_conf.wall_ms, 2),
        "response": res_conf.payload,
    })

    res_cross = server_reopened.query(sess_ana_2, "¿Cuánto gasté en alimentación este mes?", target_owner_id="owner_luis", interpreter_mode=interpreter_mode)
    transcript.append({
        "step": "9_cross_owner_blocked",
        "mode": interpreter_mode,
        "query": "¿Cuánto gasté en alimentación este mes? (target=owner_luis)",
        "wall_ms": round(res_cross.wall_ms, 2),
        "response": res_cross.payload,
    })

    summary = {
        "demo": f"FINEX Research 09 Final ({interpreter_mode})",
        "steps_executed": len(transcript),
        "transcript": transcript,
    }
    if save_json_path is not None:
        save_json_path.parent.mkdir(parents=True, exist_ok=True)
        save_json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def run_interactive_cli(interpreter_mode: str = "deterministic") -> None:
    db_path = LAB_ROOT / "data" / "demo_cli_a0.sqlite3"
    server = SecureAgentServer(db_path)
    sess_id = server.issue_demo_session("owner_ana", Role.OWNER)
    server.initialize_default_rules(sess_id)
    print(f"FINEX 09 Final CLI (modo={interpreter_mode}, sesión demo simulada: owner_ana). Escriba 'salir' para terminar.")
    while True:
        try:
            q = input(f"finex[{interpreter_mode}]> ").strip()
        except EOFError:
            break
        if q.lower() in ("salir", "exit", "quit"):
            break
        res = server.query(sess_id, q, interpreter_mode=interpreter_mode)
        print(json.dumps({"wall_ms": round(res.wall_ms, 2), **res.payload}, indent=2, ensure_ascii=False))


def main() -> int:
    parser = argparse.ArgumentParser(description="FINEX Research 09 Final Secure CLI Demo")
    parser.add_argument("--reproducible", action="store_true", help="Run reproducible academic demo")
    parser.add_argument("--interactive", action="store_true", help="Run interactive Spanish CLI")
    parser.add_argument("--mode", choices=("deterministic", "llm"), default="deterministic", help="Interpreter mode")
    parser.add_argument("--output", type=str, default=None, help="Optional JSON output path")
    args = parser.parse_args()

    if args.interactive:
        run_interactive_cli(interpreter_mode=args.mode)
        return 0

    out_path = Path(args.output) if args.output else None
    result = run_reproducible_demo(save_json_path=out_path, interpreter_mode=args.mode)
    for item in result["transcript"]:
        r = item["response"]
        print(
            f"[{item['step']}] ({item['wall_ms']} ms, src={r.get('interpretation_source', '-')}) "
            f"status={r.get('status')} exact={r.get('exact_amount_cents')} "
            f"possible={r.get('possible_amounts_cents')} period=[{r.get('period_start')},{r.get('period_end')}) "
            f"sec={r.get('security_code', '-')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
