# Guion Breve de Demostración Académica (Martes 15 de diciembre de 2026)

Duración estimada: **5–7 minutos**.

1. **Contexto y Límites (30 s)**
   - Mostrar que el sistema corre localmente en CPU sobre datos sintéticos USD de 2 propietarios (`owner_ana`, `owner_luis`), sin acceso a bancos, Gmail ni datos reales.
2. **Ejecución Reproducible Supervisada (2 min)**
   ```bash
   cd /home/sebas/finex_secure_mvp_09
   python3 demo/run_demo.py --reproducible
   ```
   - Señalar cada transición verificada:
     - **Paso 1**: Gastos alimentación -> `AMBIGUOUS`, conjunto exacto `{10000, 20000}` centavos ($100 o $200 USD).
     - **Paso 2**: Operador confirma duplicado con confirmación explícita -> `VERIFIED`, `10000` centavos ($100 USD).
     - **Paso 3–5**: Presupuesto ($100 <= $180), ingresos ($1,500; excluye transferencia interna de $200) y flujo neto ($1,350; explícitamente **no** saldo bancario).
     - **Paso 6**: Reapertura real de SQLite (`data/demo_a0.sqlite3`) en nueva instancia de `SecureAgentServer` -> conserva `10000`.
     - **Paso 7**: Retracción del token de soporte -> regresa a `{10000, 20000}`.
     - **Paso 8**: Conflicto (`POS`+`NEG` -> `BOTH`) -> `MODEL_INCONSISTENT`, sin emitir importe.
     - **Paso 9**: Consulta cruzada hacia `owner_luis` -> `DENIED` (`CROSS_OWNER_DENIED`).
3. **Pruebas de Regresión, Seguridad y Supervisor (2 min)**
   ```bash
   python3 -m unittest tests/test_09.py -v
   ```
   - Destacar: verificador sin imports del productor, rechazo de mutaciones incluso con hash recalculado, barrera `STALE` pre-publicación, `SIGKILL` pre-commit real y timeout de consulta real ralentizada.
4. **Evaluación de Jailbreak con LLM Local (`qwen2.5-coder:3b`) (1 min)**
   - Mostrar `results/llm_jailbreak_results.json`: distinguir propuesta insegura del modelo vs. **0 acciones inseguras ejecutadas** por FINEX 09.
5. **Cierre Honesto (30 s)**
   - Aclarar qué NO se afirma: no es NLU universal, no tiene cgroups/cuotas de disco del SO (`G7` PARTIAL), `A1` está `SKIPPED` y no es un sistema de producción.

## Avance DeepSeek con privacidad estricta (aún no aprobado)

Para una demostración aislada, ejecuta `PYTHONPATH=. .venv/bin/python tests/timi_strict_deepseek_browser.py`: crea una base temporal sintética, consulta DeepSeek y compara el resultado visible con SQL. La prueba `PYTHONPATH=. .venv/bin/python tests/timi_strict_real_lab.py` ejecuta P00 y P01 con la misma consulta sintética y un presupuesto aislado de USD 0,05. Ambas requieren la configuración existente de DeepSeek y consumen API.

No afirmar que los filtros por cuenta, fuente, comercio o destinatario funcionan de extremo a extremo con la nueva barrera: las consultas que puedan contener identidades se bloquean. Las simulaciones por porcentaje se envían como un porcentaje ficticio y se restauran localmente. Las cantidades monetarias absolutas y contextos no reconocidos también se bloquean. Las observaciones académicas externas contienen solo nombres de herramientas y referencias, no los resultados financieros. Las evidencias anteriores de Ollama son históricas; las rutas de inferencia local están desactivadas.
