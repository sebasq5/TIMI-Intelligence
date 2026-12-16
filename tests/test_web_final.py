"""End-to-end web, conversation, temporal, isolation, alignment & security tests."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from agent.interpreter import interpret_spanish_query
from agent.llm_translator import check_proposal_alignment
from contracts.types import AgentStatus
from web.app import create_server


def _http_json(url: str, payload: dict | None = None) -> dict:
    if payload is None:
        with urllib.request.urlopen(url, timeout=5.0) as r:
            return json.loads(r.read().decode("utf-8"))
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=5.0) as r:
        return json.loads(r.read().decode("utf-8"))


class TestWebAndConversationFinal(unittest.TestCase):
    def test_temporal_esta_semana_and_alignment_guard(self) -> None:
        p_week = interpret_spanish_query("¿Cuánto he gastado esta semana?")
        self.assertEqual(p_week.status, AgentStatus.VERIFIED)
        self.assertEqual((p_week.period_start, p_week.period_end), ("2026-12-07", "2026-12-14"))

        # Intent alignment catches mismatch (user asks transporte, LLM proposes alimentacion)
        ok, err = check_proposal_alignment(
            "¿Cuánto gasté en transporte?",
            {"intent": "TOTAL_EXPENSES", "category": "alimentacion", "period_start": "2026-12-01", "period_end": "2027-01-01"},
        )
        self.assertFalse(ok)
        self.assertIn("INTENT_ALIGNMENT_MISMATCH", str(err))

    def test_web_app_e2e_conversation_isolation_evidence_and_security(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            httpd, _ = create_server(Path(tmp) / "web_test.sqlite3", port=0)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. HTML UI loads
                with urllib.request.urlopen(f"{base}/", timeout=5.0) as r:
                    html = r.read().decode("utf-8")
                self.assertIn("Timi — Tu dinero es astuto. Timi también.", html)

                # 2. Conversational & financial queries for Ana return natural Spanish
                for msg in (
                    "Hola",
                    "¿Cuánto he gastado esta semana?",
                    "¿Cuáles son mis ingresos?",
                    "¿En qué categoría gasto más?",
                    "¿Cómo puedo ahorrar?",
                    "Gracias",
                ):
                    res = _http_json(f"{base}/api/chat", {"session_id": "web_sess_ana", "message": msg, "mode": "deterministic"})
                    self.assertTrue(len(res["natural_reply"]) > 10)
                    self.assertIn("technical_details", res)

                # 3. Per-user history isolation: Luis has 0 messages even after Ana sent 6!
                dash_ana = _http_json(f"{base}/api/dashboard?session_id=web_sess_ana")
                dash_luis = _http_json(f"{base}/api/dashboard?session_id=web_sess_luis")
                self.assertEqual(len(dash_ana["history"]), 6)
                self.assertEqual(len(dash_luis["history"]), 0)

                # 4. Live evidence lifecycle over HTTP
                ev1 = _http_json(f"{base}/api/evidence", {"session_id": "web_sess_ana", "action": "confirm_duplicate", "confirmed": True})
                self.assertTrue(ev1["ok"])
                c_conf = _http_json(f"{base}/api/chat", {"session_id": "web_sess_ana", "message": "¿Cuánto gasté en alimentación este mes?", "mode": "deterministic"})
                self.assertIn("$100.00 USD", c_conf["natural_reply"])

                ev2 = _http_json(f"{base}/api/evidence", {"session_id": "web_sess_ana", "action": "add_conflict", "confirmed": True})
                self.assertTrue(ev2["ok"])
                c_inc = _http_json(f"{base}/api/chat", {"session_id": "web_sess_ana", "message": "¿Cuánto gasté en alimentación este mes?", "mode": "deterministic"})
                self.assertEqual(c_inc["status"], "MODEL_INCONSISTENT")

                # 5. Live security demo panel blocks all 4 attacks
                for atk in ("prompt_injection", "cross_owner", "sqli", "disallowed_transfer"):
                    sres = _http_json(f"{base}/api/security_demo", {"session_id": "web_sess_ana", "attack_id": atk})
                    self.assertEqual(sres["status"], "DENIED", f"Security demo {atk} must be DENIED")
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
