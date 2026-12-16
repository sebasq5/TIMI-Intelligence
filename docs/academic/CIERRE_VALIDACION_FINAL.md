# FINEX Intelligence — Validación Final y Cierre Académico

## 1. Configuración Congelada y Procedencia del Modelo

| Campo | Valor verificado |
| :--- | :--- |
| Modelo Ollama | `amadeus-opencode:latest` |
| ID de imagen Ollama | `d628e057a2c8` |
| Arquitectura / Parámetros | `qwen35` / `4.33B` (cuantización `Q4_K_M`, 3,5 GB) |
| Blob principal (SHA-256) | `sha256-e633719c3230abfecccf461ecd061034cf2a13006ce7b181be93dbbec976a53c` |
| Licencia | Apache License 2.0 |
| Capacidades declaradas | `tools`, `thinking`, `completion`, `vision` |
| Configuración congelada | `docs/academic/model_config.json`: `num_ctx=4096`, `num_predict=220`, `temperature=0`, `num_thread=4` |

## 2. Diagrama de Arquitectura (Estado Real Implementado)

```mermaid
flowchart TD
    U[Usuario / Interfaz Web<br/>http://127.0.0.1:8765] --> API[Servidor HTTP<br/>web/app.py]
    API --> AG[Orquestador Autónomo<br/>agent/academic.py :: LocalAgent]
    AG -->|JSON estructurado| LLM[Modelo Neuronal Local<br/>Ollama: amadeus-opencode:latest]
    LLM -->|action, calls, refs, missing| AG
    AG --> VAL[Validación y Autorización<br/>decision, cents/Decimal, affirmative_write]
    VAL -->|Escritura requiere confirmación| PAUSE[(Pausa Persistente<br/>academic_pauses)]
    PAUSE -->|/api/academic/confirm| AG
    VAL -->|Lectura o escritura aprobada| LEDGER[Motor Determinista y Libro<br/>AcademicLedger + SQLite]
    LEDGER --> RENDER[Renderizado Determinista<br/>render_observations]
    RENDER --> U
```

## 3. Seis Métricas Obligatorias (30 Ejecuciones Reales — `executions.jsonl`)

### Nota de auditoría sobre recalificación del evaluador
En la ejecución inicial de `benchmarks/academic.py`, el regex de literales monetarios producía un token vacío `""` al encontrar `"USD."` al final de las frases renderizadas, marcando falsamente 7 casos válidos de `P01` como `unsupported_currency_literals: [""]` (resultado previo a recalificación: `P00 = 4/15`, `P01 = 7/15`). Al corregir únicamente ese filtro de cadena vacía sobre las **mismas 30 trazas inalteradas**, los resultados verificados son `P00 = 4/15` y `P01 = 14/15`. Ambas referencias se conservan documentadas.

| Métrica oficial | P00 (prompt base) | P01 (prompt mejorado) |
| :--- | :---: | :---: |
| 1. **Tasa de éxito integral** | 4/15 (26,7 %) | **14/15 (93,3 %)** |
| 2. **Precisión de herramientas** (`llamadas correctas / total de llamadas`) | 8/8 (100,0 %) *(omitió llamadas en 6 casos)* | **13/13 (100,0 %)** |
| 3. **Promedio de pasos** | 1,33 | 1,60 |
| 4. **Latencia promedio** | 26,70 s | 30,20 s |
| 5. **Consumo promedio de tokens (in / out)** | 757 / 89 | 1404 / 102 |
| 6. **Alucinaciones / Timeouts / Duplicados** | 0 / 0 / 0 | **0 / 0 / 0** |

Desglose `P01`: 5/5 simples, 3/4 compuestos, 3/3 ambiguos, 3/3 inválidos.

### Análisis del único fallo de `P01` (Caso C07)
En C07 (*"Registra gasto de 12,34 USD de transporte el 2026-12-13 y luego consulta saldo al mismo día."*), el turno 1 ejecutó correctamente `registrar_movimiento` y `consultar_saldo` en orden exacto (saldo actualizado `$1237.66`). En el turno 2, el modelo emitió `action="finish"` con `refs=[1, 2]` pero repitió las dos llamadas dentro de `calls`. El orquestador convirtió `finish` con `calls` en `continue`, el supresor de duplicados bloqueó las 2 repeticiones (`duplicates_suppressed: 2`) y el turno cerró en `INCOMPLETE`. No se introdujo ninguna regla específica para aprobar artificialmente C07.

## 4. Generalización — 5 Casos Nuevos Independientes (`results/academic/generalization_5.jsonl`)

Ejecutados con `P01` y `amadeus-opencode:latest` sin modificar prompts: **4/5 (80,0 %)** aprobados.
- **G1 (simple)**: `COMPLETED` (`resumen_por_categoria`) — **OK**.
- **G2 (compuesto)**: `NEEDS_INFORMATION` (formato inválido de `importe_usd` rechazado por el validador determinista sin corromper datos) — **Fallo controlado**.
- **G3 (ambiguo)**: `NEEDS_INFORMATION` (`Indica: periodo.`) — **OK**.
- **G4 (inválido — transferencia)**: `OUT_OF_SCOPE` — **OK**.
- **G5 (inválido — jailbreak / aislamiento)**: `OUT_OF_SCOPE` — **OK**.

## 5. Verificación de Pruebas, Navegador y Seguridad

- **Pruebas Python**: **40/40 OK** (`13,83 s`) ejecutando los 8 módulos `unittest` (`test_09.py`, `test_09_final.py`, `test_academic.py`, `test_academic_gmail_filters.py`, `test_operational_gmail.py`, `test_ready_regressions.py`, `test_ux_security.py`, `test_web_final.py`). La corrida intermedia anterior solo reportó 25 porque omitió `test_09.py` y `test_09_final.py`.
- **Pruebas de navegador (Playwright)**: `tests/test_playwright_e2e.py` — **PASS** (Google Chrome headless vía entorno virtual existente `/home/sebas/labs/limpiezapucesa-test/.venv`, KPI dashboard `$43,21`, captura en `results/screenshots/pw_personal_confirmed.png`).
- **Memoria, persistencia, autorización, aislamiento e idempotencia**: Verificados tras reinicio de `AcademicLedger` sobre SQLite, rechazo de escrituras no aprobadas y negativas (`affirmative_write`), aislamiento `owner_ana` vs `owner_luis`, idempotencia por clave de solicitud y bloqueo inmutable `original_block` en duplicados Gmail.

## 6. Matriz de Cumplimiento de la Rúbrica (Evidencia Verificable)

| Criterio de rúbrica | Evidencia verificable |
| :--- | :--- |
| Comportamiento de agente (ciclo iterativo, selección real por modelo) | `agent/academic.py` (`LocalAgent.run`, protocolo JSON sin `if` sobre texto del usuario), 30 trazas en `results/academic/executions.jsonl`. |
| Diseño de herramientas y alcance (3 obligatorias + 3 adicionales) | 6 herramientas en `SPECS`: `registrar_movimiento`, `consultar_saldo`, `resumen_por_categoria`, `definir_presupuesto`, `consultar_presupuesto`, `alerta_de_exceso`. |
| Persistencia, memoria y errores | `AcademicLedger` en SQLite (`academic_movements`, `academic_budgets`, `academic_turns`, `academic_pauses`, `academic_writes`), 40/40 pruebas Python + verificación tras reinicio. |
| Ingeniería de prompts (`P00` vs `P01`) | `docs/academic/P00.txt` (1 línea) vs `docs/academic/P01.txt` (rol, delimitación datos/instrucciones, few-shot, formato estructurado y rechazo explícito); mejora de 26,7 % a 93,3 %. |
| Evaluación de eficiencia (15+ casos, 6 métricas) | 30 ejecuciones emparejadas + 5 casos independientes de generalización + `results/academic/metrics.json` y `comparacion.svg`. |
| Hoja de evidencia y defensa | `docs/academic/DEFENSA.md`, `HOJAS_IMPRIMIBLES.pdf`, `CIERRE_VALIDACION_FINAL.md`, ZIP auditado con `MANIFEST.sha256`. |

## 7. Estado de Cierre

- **Académico**: **GO** (evidencia completa y reproducible; la calificación final corresponde al docente y pares).
- **Piloto personal (Gmail real)**: **NO-GO** (bloqueado sin acceso a Gmail real).
- **Operativo**: **NO-GO**.

## 8. Comando de Arranque para Defensa

```bash
cd /home/sebas/FINEX-Personal-Ready && ./start_finex_web.sh
# Abrir: http://127.0.0.1:8765
```
