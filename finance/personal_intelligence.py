"""FINEX Intelligence v1.0.1 — Unified Personal Financial Intelligence Engine.

- Excludes unverified PDF statements (equation_verified != 1) from confirmed facts.
- Never silently drops legitimate movements due to PROBABLE reconciliation links.
- Computes all counts/sources dynamically from SQLite (zero hardcoded stats).
- Respects requested period_start / period_end on every query.
- Reuses knowledge.horn_closure.compute_horn_closure for symbolic inference.
"""

from __future__ import annotations

import re
from finance.canonical import read_ledger, aggregate, audit


from pathlib import Path
from typing import Any

from contracts.types import HornRule, Polarity, SignedAtom
from knowledge.horn_closure import compute_horn_closure

DEFAULT_PERIOD_START = "2026-09-16"
DEFAULT_PERIOD_END = "2026-12-16"


def _atom(pred: str, arg: str = "owner", pol: Polarity = Polarity.POS) -> SignedAtom:
    return SignedAtom(predicate=pred, args=(arg,), polarity=pol)


class PersonalFinancialIntelligence:
    """Unified, SQLite-backed, Horn-verified personal financial query engine."""

    def __init__(
        self,
        db_path: str | Path,
        period_start: str = DEFAULT_PERIOD_START,
        period_end: str = DEFAULT_PERIOD_END,
    ) -> None:
        self.db_path = Path(db_path)
        self.period_start = period_start
        self.period_end = period_end

    def snapshot(self, owner_id: str, period_start=None, period_end=None):
        p_start = period_start or self.period_start
        p_end = period_end or self.period_end
        view = read_ledger(self.db_path, owner_id, p_start, p_end)
        rows = view["records"]
        verified_stmts = view["statements"]
        gmail_rows = view["scoped"]

        def amount(items, kind):
            return sum(r["amount_cents"] for r in items if r["tx_type"] == kind)

        total_income_cents = amount(rows, "INCOME")
        total_expense_cents = amount(rows, "EXPENSE")
        internal_transfer_cents = sum(m["amount_cents"] for m in view["internal"])
        facts = aggregate(rows)
        recurring = facts["recurring_expenses"]
        months = list(facts["by_month"].items())
        complete = [
            m["expense_cents"] for ym, m in months if p_start[:7] < ym < p_end[:7]
        ]
        expenses_increasing = len(complete) > 1 and complete[-1] > complete[-2]
        gmail_pending = [
            g for g in gmail_rows if g["verification_status"] == "PENDING_REVIEW"
        ]
        gmail_incomplete = [
            g for g in gmail_rows if g["verification_status"] == "INCOMPLETE"
        ]

        def _pdate(lbl: str | None) -> str:
            if not lbl:
                return ""
            m = re.match(r"(\d{2})[/-](\d{2})[/-](20\d{2})", lbl)
            return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else lbl

        latest_balances: dict[tuple, dict[str, Any]] = {}
        for s in sorted(verified_stmts, key=lambda x: _pdate(x.get("period_label"))):
            latest_balances[(s["entity"], s["masked_account"])] = {
                "entity": s["entity"],
                "account": s["masked_account"],
                "cutoff_date": s["period_label"],
                "closing_balance_cents": s["closing_balance_cents"],
                "equation_verified": True,
            }

        # Symbolic Horn closure inference (knowledge.horn_closure.compute_horn_closure)
        base_atoms = []
        if verified_stmts:
            base_atoms.append(_atom("has_verified_statements"))
        if gmail_pending:
            base_atoms.append(_atom("has_pending_review"))
        if gmail_incomplete:
            base_atoms.append(_atom("has_incomplete_records"))
        if expenses_increasing:
            base_atoms.append(_atom("expenses_increasing"))
        if recurring:
            base_atoms.append(_atom("has_recurring_expenses"))
        if internal_transfer_cents > 0:
            base_atoms.append(_atom("has_internal_transfers"))
        if total_income_cents > total_expense_cents:
            base_atoms.append(_atom("positive_net_flow"))

        rules = [
            HornRule(
                "R1",
                (_atom("has_verified_statements"),),
                _atom("historical_balance_available"),
            ),
            HornRule(
                "R2",
                (_atom("has_pending_review"),),
                _atom("provisional_uncertainty_present"),
            ),
            HornRule(
                "R3",
                (_atom("has_incomplete_records"),),
                _atom("provisional_uncertainty_present"),
            ),
            HornRule(
                "R4",
                (_atom("expenses_increasing"), _atom("has_recurring_expenses")),
                _atom("recommend_review_recurring"),
            ),
        ]
        closure = compute_horn_closure(base_atoms, rules)
        inferred_flags = sorted(
            a.predicate for a in closure.derived if a.polarity == Polarity.POS
        )

        facts.update(
            verified_statements_count=len(verified_stmts),
            unverified_statements_excluded=view["unverified"],
            documentary_movements_in_period=sum(
                r["id"].startswith("pdf:") for r in rows
            )
            + len(view["internal"]),
            total_income_cents=total_income_cents,
            total_expense_cents=total_expense_cents,
            net_flow_cents=total_income_cents - total_expense_cents,
            internal_transfer_cents=internal_transfer_cents,
            latest_verified_historical_balances=list(latest_balances.values()),
        )
        verified = sum(l["match_level"] == "VERIFIED_REF_AMOUNT" for l in view["links"])
        extra_i = amount(view["provisional"], "INCOME")
        extra_e = amount(view["provisional"], "EXPENSE")
        bounds = dict(
            pending_review_count=len(gmail_pending),
            incomplete_count=len(gmail_incomplete),
            duplicate_candidates_count=sum(
                g["verification_status"] == "DUPLICATE_CANDIDATE" for g in gmail_rows
            ),
            verified_reconciliation_links=verified,
            probable_reconciliation_links=len(view["links"]) - verified,
            income_interval_cents=[total_income_cents, total_income_cents + extra_i],
            expense_interval_cents=[total_expense_cents, total_expense_cents + extra_e],
            uncertain_dates=len(view["uncertain"]),
            statement_gaps=len(view["gaps"]),
            unquantified=sum(k.startswith("gmail:") for k in view["excluded"])
            - verified,
            zero_rows=sum(k.startswith("pdf:") for k in view["excluded"]),
        )
        bounds["net_interval_cents"] = [
            facts["net_flow_cents"] - extra_e,
            facts["net_flow_cents"] + extra_i,
        ]
        errors = audit(view, facts, bounds)
        return dict(
            period=dict(start=p_start, end=p_end),
            facts=facts,
            provisional_and_uncertainty=bounds,
            sources=[
                "Extractos con ecuación verificada",
                "Gmail confirmado sin coincidencias",
            ],
            symbolic_inference=dict(
                engine="knowledge.horn_closure.compute_horn_closure",
                rounds=closure.rounds,
                derived_flags=inferred_flags,
            ),
            records=rows,
            provisional_records=view["provisional"],
            provenance={
                source: {
                    kind: amount(
                        [r for r in rows if r["id"].startswith(source + ":")], kind
                    )
                    for kind in ("INCOME", "EXPENSE")
                }
                for source in ("gmail", "pdf")
            },
            audit=dict(
                errors=errors,
                gaps=view["gaps"],
                uncertain=view["uncertain"],
                excluded=view["excluded"],
                included=[r["id"] for r in rows],
                provisional=[(r["id"], r["candidates"]) for r in view["provisional"]],
            ),
        )
