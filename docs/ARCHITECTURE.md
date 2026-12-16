# Arquitectura — FINEX Research 09 (A0)

## Flujo de Ejecución (Ruta Pública Única)
```
CLI / Cliente
  └─> SecureAgentServer (agent/server.py)
        ├─ Emite sesión demo simulada (owner_id, role, allowed_actions, auth_epoch)
        ├─ Fija ruta SQLite controlada (nunca desde el usuario/LLM)
        └─> External Process Supervisor (resources/supervisor.py)
              ├─ Entorno limpio (sin secretos), plazo monotónico, límites 64/256 KiB
              └─> Worker Aislado (resources/worker_entry.py)
                    ├─ Input Guard (security/guards.py)
                    ├─ External Auth Gate (role AND allowed_actions AND auth_epoch)
                    ├─ Controlled Spanish Interpreter (agent/interpreter.py)
                    ├─ SQLite Snapshot Transaccional (storage/sqlite_store.py)
                    ├─ Horn Closure A0 (knowledge/horn_closure.py)
                    ├─ Exact Integer-Cent Finance Engine (finance/engine.py)
                    └─ Independent Pre-Publish Verifier (verification/verifier.py)
                          ├─ ZERO imports de finance.engine
                          ├─ Referencia financiera independiente (reference/independent_finance_ref.py)
                          ├─ Referencia Horn independiente (reference/independent_ref.py)
                          └─ Barrera de actualidad (live state_epoch y auth_epoch)
```

## Decisiones Clave de Integración
1. **A0 obligatorio / A1 `SKIPPED`**: Recomposición completa de clausura positiva de Horn desde `support_tokens` activos.
2. **Tokens de soporte individuales**: Dos eventos distintos con igual átomo crean dos tokens independientes; retractar uno no elimina el otro.
3. **LLM desacoplado (P2)**: Si se activa `agent/llm_translator.py`, el LLM únicamente propone un JSON cerrado (`{intent, category, period_start, period_end, tx_pair}`) sin credenciales, rutas ni ejecución directa de herramientas.
