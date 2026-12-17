"""Opt-in Playwright audit. Run from project root with python -m tests.personal_browser_audit.
Requires local data and configured DeepSeek. Never changes original ledger or OAuth sessions.
"""

import sqlite3, tempfile, threading, os
from pathlib import Path
from playwright.sync_api import sync_playwright
from web.app import create_server
from resources.cost_guard import CostGuard
from agent.providers import ProviderFactory

questions = [
    "¿Qué eres?",
    "¿Qué sabes sobre mis finanzas?",
    "Analiza mis hábitos financieros de los últimos tres meses",
    "hola",
    "¿Quién eres?",
    "¿Qué puedes hacer?",
    "¿Qué sabes de mí?",
    "¿Cómo están mis finanzas?",
    "¿Qué hábitos tengo?",
    "¿En qué puedo mejorar?",
    "¿Por qué?",
    "¿Y el mes anterior?",
]
oracle = Path(__file__).with_name("personal_oracle.sql").read_text()


def verify(db, email, d, visible):
    params = dict(owner=email, **d["period"])

    def query(sql):
        return db.execute("WITH rows AS (" + oracle + ") " + sql, params).fetchall()

    ids = query("SELECT k FROM rows WHERE NOT provisional")
    assert len(ids) == len(set(ids)) and sorted(x[0] for x in ids) == sorted(
        d["audit"]["included"]
    )
    totals = query(
        "SELECT sum(max(cents,0)),sum(max(-cents,0)),sum(cents) FROM rows WHERE NOT provisional"
    )[0]
    high = query("SELECT sum(max(cents,0)),sum(max(-cents,0)) FROM rows")[0]
    for j, k in enumerate(("income", "expense")):
        assert d["uncertainty"][k + "_interval_cents"] == [totals[j], high[j]]
    assert d["uncertainty"]["net_interval_cents"] == [
        totals[0] - high[1],
        high[0] - totals[1],
    ]
    for source, inc, exp in query(
        "SELECT substr(k,1,instr(k,':')-1),sum(max(cents,0)),sum(max(-cents,0)) FROM rows WHERE NOT provisional GROUP BY 1"
    ):
        assert d["provenance"][source] == {"INCOME": inc, "EXPENSE": exp}
    assert not d["audit"]["errors"]
    if d["audit"]["gaps"]:
        assert d["status"] == "PARTIAL"
    months = query(
        "SELECT substr(tx_date,1,7),sum(max(cents,0)),sum(max(-cents,0)) FROM rows WHERE NOT provisional GROUP BY 1 ORDER BY 1"
    )
    cats = query(
        "SELECT cat,-sum(cents) FROM rows WHERE NOT provisional AND cents<0 GROUP BY 1"
    )
    assert (
        sum(x[1] for x in months) == totals[0]
        and sum(x[2] for x in months) == sum(x[1] for x in cats) == totals[1]
    )
    assert totals[2] == totals[0] - totals[1]

    def fmt(v):
        return f"{abs(v) / 100:,.2f}".translate(str.maketrans(",.", ".,"))

    for t in d["trace"]:
        r = t["result"]
        if t["tool"] == "resumen_financiero":
            assert (
                tuple(
                    r[k]
                    for k in (
                        "total_income_cents",
                        "total_expense_cents",
                        "net_flow_cents",
                    )
                )
                == totals
            )
            assert all(fmt(x) in visible for x in totals)
        elif t["tool"] == "evolucion_mensual":
            assert [
                (k, v["income_cents"], v["expense_cents"])
                for k, v in r["by_month"].items()
            ] == months
            for ym, i, e in months:
                assert any(
                    ym in line and fmt(i) in line and fmt(e) in line
                    for line in visible.splitlines()
                )
        elif t["tool"] == "gastos_por_rubro":
            assert {
                x["description"]: x["amount_cents"] for x in r["top_expense_categories"]
            } == dict(cats)
            assert all(k in visible and fmt(v) in visible for k, v in cats)
        elif t["tool"] == "gastos_recurrentes":
            rec = query("""SELECT upper(merchant),count(*),-sum(cents) FROM rows WHERE NOT provisional AND cents<0
    AND upper(merchant) NOT IN ('NO ESPECIFICADO','MOVIMIENTO BANCARIO','DESCONOCIDO','SIN COMERCIO','')
    GROUP BY 1 HAVING count(DISTINCT tx_date)>1""")
            assert sorted(
                (v["description"], v["count"], v["total_cents"])
                for v in r["recurring_expenses"]
            ) == sorted(rec)
            count, days, largest = query(
                "SELECT count(*),count(distinct tx_date),-min(cents) FROM rows WHERE NOT provisional AND cents<0"
            )[0]
            assert f"{count} gastos en {days}" in visible and fmt(largest) in visible
            unusual = query(""", expenses AS (SELECT -cents AS n FROM rows WHERE NOT provisional AND cents<0 ORDER BY n),
   mid AS (SELECT avg(n) AS med FROM (SELECT n FROM expenses LIMIT 2-(SELECT count(*)%2 FROM expenses)
   OFFSET (SELECT (count(*)-1)/2 FROM expenses))) SELECT count(*) FROM expenses,mid WHERE n>3*med""")[
                0
            ][0]
            if count >= 8:
                assert r["unusual_expenses_count"] == unusual


def main():
    src = Path("data/personal_imported.sqlite3").absolute()
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        db = Path(tmp) / "personal_imported.sqlite3"
        c = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        clone = sqlite3.connect(db)
        c.backup(clone)
        c.close()
        (email,) = clone.execute("select account_email from pilot_quota").fetchone()
        httpd, state = create_server(Path(tmp) / "demo.sqlite3", port=0)
        state.personal_agent.provider, _ = ProviderFactory.build(
            CostGuard("data/api_cost_guard.sqlite3")
        )
        original = state.personal_agent.provider.chat_decision

        def capture(**kw):
            payload = kw["user_payload"]
            assert (
                set(payload) <= {"solicitud", "contexto"}
                and payload["solicitud"] in questions
            )
            assert type(payload.get("contexto", False)) is bool
            return original(**kw)

        state.personal_agent.provider.chat_decision = capture
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:" + str(httpd.server_port)
        b = pw.chromium.launch(executable_path=os.environ.get("FINEX_CHROMIUM"))
        ctx = b.new_context()
        ctx.add_cookies(
            [
                dict(
                    name="finex_personal_sid",
                    value=state.issue_personal_cookie_session(email),
                    url=base,
                    httpOnly=True,
                    sameSite="Lax",
                )
            ]
        )
        p = ctx.new_page()
        p.goto(base + "/?mode=personal&view=assistant")
        p.get_by_text("Omitir", exact=True).click()
        p.wait_for_selector("#chatInput:enabled")
        for i, q in enumerate(questions):
            p.fill("#chatInput", q)
            with p.expect_response(
                lambda r: r.url.endswith(("/api/personal/chat", "/api/greeting")),
                timeout=95000,
            ) as rr:
                p.click("#chatSendBtn")
            d = rr.value.json()
            p.locator(".reply").nth(i).wait_for(timeout=95000)
            visible = p.locator(".reply").last.inner_text()
            print(i + 1, q, d["status"], d.get("provider"), d.get("period", ""))
            if i == 3:
                assert "Hola" in visible
            else:
                expected = d["natural_reply"].replace("FINEX", "Timi").replace("cabeceras","totales del extracto")
                assert " ".join(expected.split()) in " ".join(visible.split()) and d["provider"] == "deepseek"
            assert not any(
                x in visible
                for x in (
                    "has_internal",
                    "positive_net",
                    "has_incomplete",
                    "savings_capacity",
                )
            )
            if i in (0, 3, 4, 5, 6):
                assert d["status"] == "INFO"
            else:
                assert d["status"] in ("PARTIAL", "COMPLETED")
                verify(clone, email, d, visible)
                if i == 2:
                    assert {
                        "resumen_financiero",
                        "evolucion_mensual",
                        "gastos_recurrentes",
                        "gastos_por_rubro",
                    } <= {t["tool"] for t in d["trace"]}
                if i == 9:
                    previous = d["period"]
                if i == 10:
                    assert d["period"] == previous
                if i == 11:
                    assert d["period"]["end"] < previous["end"] and d["period"][
                        "start"
                    ].endswith("-01")
        b.close()
        httpd.shutdown()
        httpd.server_close()
        clone.close()


if __name__ == "__main__":
    main()
