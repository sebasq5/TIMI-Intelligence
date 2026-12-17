"""Owner-scoped, read-only ledger projection. Dates are inclusive, amounts are cents."""

from collections import Counter, defaultdict
from datetime import date
from statistics import median
import sqlite3


def valid_day(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def category(value):
    label = (value or "").strip().replace("_", " ").lower()
    return {
        "": "Sin clasificar",
        "sin clasificar": "Sin clasificar",
        "alimentacion": "Alimentación",
        "otros": "Otros",
    }.get(label, label.capitalize())


def read_ledger(path, owner, start, end):
    if not valid_day(start) or not valid_day(end) or start > end:
        raise ValueError("Período inválido")
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    try:
        con.execute("BEGIN")
        tables = {
            r[0]
            for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }

        def rows(table):
            if table not in tables:
                return []
            return [
                dict(r)
                for r in con.execute(
                    f"SELECT * FROM {table} WHERE owner_id=?", (owner,)
                )
            ]

        statements = rows("bank_statements")
        movements = rows("statement_movements")
        mail = rows("imported_transactions")
        links = rows("reconciliation_links")
        transfer_review = rows("statement_transfer_review")
        classifications = rows("timi_classifications")
    finally:
        con.close()

    verified = {s["gmail_msg_id"]: s for s in statements if s["equation_verified"] == 1}
    docs = [m for m in movements if m["statement_msg_id"] in verified]
    doc_by_id = {m["id"]: m for m in docs}
    transfer_decisions = {r["statement_movement_id"]: r["status"] for r in transfer_review}
    linked = defaultdict(list)
    for link in links:
        if link["statement_movement_id"] in doc_by_id:
            linked[link["gmail_tx_id"]].append(link)
    records, provisional, uncertain, internal, excluded = [], [], [], [], []
    errors, gaps, scoped = [], [], []
    totals = defaultdict(Counter)
    in_scope = set()
    seen = set()
    fingerprints = {}
    candidates = defaultdict(list)
    for m in docs:
        source = m["statement_msg_id"]
        key = f"pdf:{m['id']}"
        signed = m["signed_cents"]
        if not isinstance(signed, int) or abs(signed) != m["amount_cents"]:
            errors.append(["invalid_amount", key])
            continue
        kind = "INCOME" if signed > 0 else "EXPENSE"
        totals[source][kind] += abs(signed)
        if not valid_day(m["tx_date"]):
            uncertain.append(key)
            continue
        candidates[m["entity"], kind, abs(signed)].append(m)
        if not start <= m["tx_date"] <= end:
            continue
        in_scope.add(source)
        ident = (verified[source]["pdf_sha256"] or source, m["row_index"])
        if ident in seen:
            errors.append(["duplicate_document_row", key])
            continue
        seen.add(ident)
        fingerprint = (
            m["entity"],
            m["masked_account"],
            m["tx_date"],
            m["doc_ref"],
            signed,
            m["running_balance_cents"],
            m["description"],
        )
        if signed and m["doc_ref"] and m["running_balance_cents"] is not None:
            if fingerprint in fingerprints:
                errors.append(["duplicate_bank_entry", fingerprints[fingerprint], key])
                continue
            fingerprints[fingerprint] = key
        if signed == 0:
            excluded.append(key)
            continue
        row = dict(
            id=key,
            tx_date=m["tx_date"],
            amount_cents=abs(signed),
            tx_type=kind,
            entity=m["entity"],
            merchant=m["description"],
            category="Sin clasificar",
        )
        decision = transfer_decisions.get(m["id"])
        if decision == "PENDING":
            provisional.append(dict(row, candidates=[], status="TRANSFER_REVIEW"))
        elif decision == "OWN" or (decision is None and m["is_internal_transfer"]):
            internal.append(m)
        else:
            records.append(row)
    for source in in_scope:
        s = verified[source]
        for kind, field in (
            ("EXPENSE", "total_debits_cents"),
            ("INCOME", "total_credits_cents"),
        ):
            if s[field] is not None and abs(s[field]) != totals[source][kind]:
                gaps.append(
                    dict(
                        statement=statements.index(s) + 1,
                        kind=kind,
                        header=abs(s[field]),
                        rows=totals[source][kind],
                        ids=[m["id"] for m in docs if m["statement_msg_id"] == source],
                    )
                )
    for g in mail:
        status = g["verification_status"]
        if status == "REJECTED":
            continue
        key = f"gmail:{g['id']}"
        if not valid_day(g["tx_date"]):
            uncertain.append(key)
            continue
        if not start <= g["tx_date"] <= end:
            continue
        scoped.append(g)
        if status not in ("CONFIRMED", "PENDING_REVIEW", "DUPLICATE_CANDIDATE"):
            continue
        amount, kind = g["amount_cents"], g["tx_type"]
        if (
            not isinstance(amount, int)
            or amount < 0
            or kind not in ("INCOME", "EXPENSE")
        ):
            excluded.append(key)
            continue
        if g["gmail_msg_id"] in seen:
            errors.append(["duplicate_message", key])
            continue
        seen.add(g["gmail_msg_id"])
        matches = linked[g["id"]]
        exact = [
            doc_by_id[l["statement_movement_id"]]
            for l in matches
            if l["match_level"] == "VERIFIED_REF_AMOUNT"
        ]
        if exact:
            m = exact[0]
            if (
                len(exact) != 1
                or m["amount_cents"] != amount
                or (m["signed_cents"] > 0) != (kind == "INCOME")
            ):
                errors.append(["conflicting_link", key, m["id"]])
            excluded.append(key)
            continue
        # The legacy matcher only persisted unique candidates. Keep ambiguous
        # same-direction matches outside the base even when no link was saved.
        possible = [
            m["id"]
            for m in candidates[g["entity"], kind, amount]
            if abs(
                (
                    date.fromisoformat(m["tx_date"]) - date.fromisoformat(g["tx_date"])
                ).days
            )
            <= 1
        ]
        possible = sorted(set(possible + [l["statement_movement_id"] for l in matches]))
        row = dict(
            id=key,
            tx_date=g["tx_date"],
            amount_cents=amount,
            tx_type=kind,
            entity=g["entity"],
            merchant=g["merchant"],
            category=category(g["category"]),
        )
        if status != "CONFIRMED" or possible:
            provisional.append(dict(row, candidates=possible, status=status))
        else:
            records.append(row)
    annotations = {r['record_id']:r for r in classifications if r['state']=='active'}
    for row in records:
        annotation = annotations.get(row['id'])
        if annotation and (row['category']=='Sin clasificar' or row['category']==annotation['category'] or (row['tx_type']=='INCOME' and row['category']=='Ingresos')):
            row['category'] = annotation['category']
            row['subcategory'] = annotation['subcategory']
            row['classification_provenance'] = annotation['provenance']
    scoped_ids = {g["id"] for g in scoped}
    return dict(
        records=records,
        provisional=provisional,
        uncertain=uncertain,
        internal=internal,
        gaps=gaps,
        errors=errors,
        excluded=excluded,
        scoped=scoped,
        statements=[s for k, s in verified.items() if k in in_scope],
        unverified=len(statements) - len(verified),
        links=[l for l in links if l["gmail_tx_id"] in scoped_ids],
    )


def aggregate(rows):
    months = defaultdict(lambda: dict(income_cents=0, expense_cents=0, count=0))
    categories = Counter()
    merchants = defaultdict(list)
    expenses = []
    for r in rows:
        month = months[r["tx_date"][:7]]
        month["count"] += 1
        month[r["tx_type"].lower() + "_cents"] += r["amount_cents"]
        if r["tx_type"] == "EXPENSE":
            expenses.append(r)
            categories[r["category"]] += r["amount_cents"]
            label = " ".join((r["merchant"] or "").upper().split())
            if label not in (
                "",
                "NO ESPECIFICADO",
                "MOVIMIENTO BANCARIO",
                "DESCONOCIDO",
                "SIN COMERCIO",
            ):
                merchants[label].append(r)
    recurring = []
    for name, group in merchants.items():
        days = sorted(date.fromisoformat(r["tx_date"]) for r in group)
        if len(set(days)) < 2:
            continue
        amounts = [r["amount_cents"] for r in group]
        monthly = (
            len(days) >= 3
            and max(amounts) == min(amounts)
            and all(25 <= (b - a).days <= 35 for a, b in zip(days, days[1:]))
        )
        recurring.append(
            dict(
                description=name,
                count=len(days),
                total_cents=sum(amounts),
                monthly=monthly,
            )
        )
    recurring.sort(key=lambda r: -r["total_cents"])
    amounts = [r["amount_cents"] for r in expenses]
    threshold = 3 * median(amounts) if len(amounts) >= 8 else None
    unusual = [
        r for r in expenses if threshold is not None and r["amount_cents"] > threshold
    ]
    return dict(
        by_month=dict(sorted(months.items())),
        expense_count=len(expenses),
        active_days=len({r["tx_date"] for r in expenses}),
        largest=max(amounts, default=0),
        recurring_expenses=recurring,
        unusual_expenses_count=len(unusual),
        threshold=threshold,
        top_expense_categories=[
            dict(description=k, amount_cents=v) for k, v in categories.most_common()
        ],
    )


def audit(view, facts, bounds):
    """Independently regroup by membership, and retain the IDs behind any discrepancy."""
    errors = list(view["errors"])
    rows = view["records"]
    all_rows = rows + view["provisional"]
    ids = Counter(r["id"] for r in all_rows)
    errors.extend(["duplicate", k] for k, v in ids.items() if v != 1)

    def check(label, actual, group, expected=None):
        if expected is None:
            expected = sum(r["amount_cents"] for r in group)
        if actual != expected:
            errors.append([label, actual, expected, [r["id"] for r in group]])

    months = facts["by_month"]
    for kind in ("income", "expense"):
        group = [r for r in rows if r["tx_type"] == kind.upper()]
        total = facts["total_" + kind + "_cents"]
        check(kind, total, group)
        check(kind + "_months", sum(m[kind + "_cents"] for m in months.values()), group)
        for month in set(months) | {r["tx_date"][:7] for r in group}:
            check(
                kind + month,
                months.get(month, {}).get(kind + "_cents", 0),
                [r for r in group if r["tx_date"].startswith(month)],
            )
        lo, hi = bounds[kind + "_interval_cents"]
        check(kind + "_lower", lo, group)
        check(
            kind + "_upper", hi, [r for r in all_rows if r["tx_type"] == kind.upper()]
        )
        if hi < lo or lo < 0:
            errors.append(["interval", kind])
    expenses = [r for r in rows if r["tx_type"] == "EXPENSE"]
    cats = facts["top_expense_categories"]
    check("categories", sum(c["amount_cents"] for c in cats), expenses)
    for label in {c["description"] for c in cats} | {r["category"] for r in expenses}:
        check(
            label,
            sum(c["amount_cents"] for c in cats if c["description"] == label),
            [r for r in expenses if r["category"] == label],
        )
    check(
        "net",
        facts["net_flow_cents"],
        rows,
        sum(r["amount_cents"] * (1 if r["tx_type"] == "INCOME" else -1) for r in rows),
    )
    low_i, high_i = bounds["income_interval_cents"]
    low_e, high_e = bounds["expense_interval_cents"]
    if bounds["net_interval_cents"] != [low_i - high_e, high_i - low_e]:
        errors.append(["net_interval", [r["id"] for r in all_rows]])
    return errors
