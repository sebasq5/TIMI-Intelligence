# FINEX Intelligence v1.0

Asistente financiero personal neurosimbólico de ejecución local, con razonamiento determinista, verificación contable independiente, integración Gmail en solo lectura y evaluación académica reproducible.

## Arranque rápido

```bash
cd /home/sebas/FINEX-Personal-Ready && ./start_finex_web.sh
# Abrir en el navegador: http://127.0.0.1:8765
```

## Arquitectura definitiva

- **Interfaz Web (`web/static/`)**: Dashboard, Asistente conversacional, Movimientos, Revisión masiva, Cuentas/Gmail, Seguridad y Evaluación académica.
- **Servidor HTTP (`web/app.py`)**: Sesiones personales aisladas por correo verificado, endpoints de sincronización histórica no bloqueante, revisión individual/masiva y reprocesamiento por `gmail_msg_id`.
- **Agente Académico (`agent/academic.py`)**: Ciclo iterativo con `amadeus-opencode:latest` (`Qwen3.5-4.33B Q4_K_M`, Apache 2.0, `num_ctx=4096`, `num_predict=220`, `temperature=0`), 6 herramientas financieras, pausas persistentes con confirmación y continuación, renderizado determinista.
- **Motor Documental y Conciliación (`gmail_integration/`)**:
  - `client.py`: Gmail API `gmail.readonly` con paginación `pageToken`, reintentos controlados y normalización HTML por celdas.
  - `extractor.py`: extracción determinista con `Decimal` en centavos enteros para Banco Pichincha (incluyendo tablas de dos columnas `T02`, 1 dígito decimal y `Valor + Comisión = Total`) y Deuna (`deunaapp.com`).
  - `statement_verifier.py`: extracción en memoria de estados de cuenta PDF vía `pdftotext` (sin persistir PDFs), verificación exacta `Saldo final = Saldo inicial + Créditos + Interés - Débitos`, continuidad entre cortes consecutivos y conciliación `PDF ↔ Gmail` sin doble conteo (`reconciliation_links`).
  - `historical_sync.py`: sincronización histórica paginada y reanudable de los últimos 3 meses (`America/Guayaquil`).
- **Motor de Inteligencia Financiera Personal (`finance/personal_intelligence.py`)**:
  - Reutiliza `knowledge/horn_closure.py` (`compute_horn_closure`, cierre positivo de Horn A0 con manejo de conflictos `SupportState.BOTH` sin explosión lógica) y `contracts/types.py`.
  - Unifica `bank_statements`, `statement_movements`, `imported_transactions` y `reconciliation_links` distinguiendo `[Hecho]`, `[Inferencia]`, `[Recomendación justificada]` y `[Limitaciones]`.

## Resultados verificados (v1.0.0)

- **Evaluación académica (30 ejecuciones reales)**: `P01 = 14/15 (93,3 %)`, precisión de llamadas `13/13 (100 %)`, `0` timeouts, `0` alucinaciones, `0` escrituras duplicadas. Generalización independiente: `4/5 (80 %)`.
- **Reconstrucción documental real (3 meses, `2026-09-16` a `2026-12-16`)**: `782` correos procesados (`740` Banco Pichincha, `42` Deuna), **8/8 estados de cuenta mensuales verificados matemáticamente (`discrepancy_cents = 0`)**, **5/5 continuidades entre cortes `true`**, **520/520 movimientos documentales íntegros**, **10/10 consultas de aceptación aprobadas**.
- **Pruebas automatizadas**: **53/53 pruebas Python en verde** + **Playwright E2E PASS** (Chrome headless).

## Seguridad, privacidad y alcance

- Procesamiento exclusivamente local; Gmail en modo `gmail.readonly`; sin envío de datos bancarios a modelos externos; sin almacenamiento permanente de cuerpos de correo ni PDFs; sin confirmación automática de movimientos.
- El aprendizaje adaptativo avanzado, las predicciones y la autonomía proactiva quedan reservados para **v2.0**.
