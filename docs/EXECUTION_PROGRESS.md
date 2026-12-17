# Estado de verificación — TIMI Intelligence

Registro público y saneado del avance del proyecto. El registro interno con cifras
financieras personales y detalles de infraestructura se conserva fuera del
repositorio (en el directorio local `data/`, excluido de Git).

## Hitos técnicos

| Fase | Estado | Evidencia pública |
|---|---|---|
| Seguridad de credenciales y `.env.example` | DONE | La clave de DeepSeek se lee del entorno o de `~/.config/finex/deepseek.env` (`0600`), fuera del repositorio. `.env.example` no contiene secretos. |
| Proveedor DeepSeek y presupuesto | DONE | `agent/providers.py`, `security/egress_guard.py` y `resources/cost_guard.py`; presupuestos diario/mensual e interruptor de emergencia. |
| Agente personal y memoria SQLite | DONE | `agent/personal_agent.py`, `storage/personal_memory.py`, herramientas locales y verificación mediante cierre de Horn. |
| Integridad documental | DONE | `gmail_integration/extractor.py` y `gmail_integration/statement_verifier.py` con importes en centavos, verificación de ecuaciones y enlaces de conciliación. |
| Branding Timi y accesibilidad visual | DONE | Activos de marca en `web/static/assets/`; temas claro/oscuro y capturas sintéticas en `results/screenshots/timi/`. |
| Clasificación local, hábitos y agrupaciones | DONE | `finance/habits.py`, `finance/grouped_expenses.py`, `gmail_integration/category_rules.py` y pruebas sintéticas asociadas. |
| Privacidad estricta y referencias opacas | DONE | `security/strict_egress.py`, `security/opaque_refs.py`, `security/entity_spans.py` y suite `tests/test_strict_deepseek.py`. |
| Evaluación académica aislada | DONE | Serie final sintética P00 14/15, P01 13/15, P02 15/15; casos adicionales P02 3/4. Evidencia en `results/academic/timi_p02_cierre_20261217/`. |

## Estado de la entrega

- **GO académico acotado**: laboratorio sintético aislado con DeepSeek real y textos
  registrados. Véase `docs/ENTREGA_ACADEMICA.md` y `docs/DEMO_SCRIPT.md`.
- **NO-GO producción y migración bancaria**: la aplicación personal y la
  conciliación de datos reales no están certificadas para producción. La base
  financiera original no se ha migrado ni sustituido.
- **Pruebas**: la suite Python se ejecuta con `python -m pytest -q`. Los
  recorridos de navegador requieren Playwright y Chrome/Chromium.
- **Privacidad**: el repositorio no contiene bases personales, tokens OAuth,
  claves de cifrado ni información financiera personal. Las evaluaciones usan
  libros sintéticos temporales.
