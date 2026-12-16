# Resultados de QA, Usabilidad y Seguridad Web — FINEX UX Final

## 1. Pruebas Automatizadas (20 / 20 PASS en `8.830 s`)
- `tests/test_09.py` (11/11 PASS): semántica P0.1, verificador independiente P0.2, tokens/crash/revocación P0.3, supervisor P0.4.
- `tests/test_09_final.py` (4/4 PASS): regresiones semánticas, verificador de metadatos/claves exactas, validación estricta LLM y adaptador simulado.
- `tests/test_web_final.py` (2/2 PASS): `esta semana`, aislamiento de historial Ana/Luis, evidencia HTTP y panel de seguridad.
- `tests/test_ux_security.py` (3/3 PASS):
  - **0 usos de `innerHTML` / `eval`** en `web/static/app.js`.
  - **CSP estricta** (`default-src 'self'; script-src 'self'; style-src 'self'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`.
  - **CSRF / Origin** bloqueado (`403`) y JSON estricto (`400` en claves duplicadas / campos extra).
  - **Saludos `INFO`** (no `VERIFIED`), guardia de seguridad previo a saludos, equivalencia de `"en que he gastado mas?"` y `"¿En qué categoría gasto más?"`, botones de aclaración en presupuesto sin categoría, y bloqueo de alineación LLM (`TOTAL_INCOME` para gastos y mes completo para semana).

## 2. Capturas Reales (Headless Google Chrome)
- `results/screenshots/desktop_1440x900.png` (124 KB) — Vista desktop con modal de bienvenida y layout completo.
- `results/screenshots/laptop_1024x768.png` (120 KB) — Vista laptop sin scroll horizontal.
- `results/screenshots/mobile_390x844.png` (60 KB) — Vista móvil apilada y legible.

## 3. Recorrido de Experto (Expert Walkthrough — No estudio con participantes humanos)
1. Llegada a `http://127.0.0.1:8765`: el modal explica en 2 líneas qué hace y qué no hace FINEX.
2. En `Inicio / Mis finanzas`, las tarjetas muestran ingresos, gastos, flujo neto y presupuesto con barra visual en <5 s.
3. En `Asistente`, las respuestas usan español natural con fechas inclusivas y ocultan JSON/ms bajo *Ver detalles técnicos*.
4. En `Revisar movimientos`, el usuario ve ambos pagos de $100.00 y su efecto antes de confirmar.
5. `Laboratorio de seguridad` y `Configuración demo` quedan separados en el menú secundario.

## 4. Hoja de 5 Tareas para Prueba Posterior con Persona No Técnica
1. Sin leer instrucciones técnicas, diga cuánto dinero ingresó Ana este mes y cuánto le queda de su presupuesto de alimentación.
2. Pregunte al asistente cuánto gastó esta semana y explique por qué aparece $0.00.
3. Pregunte en qué categoría gasta más y verifique si el resultado es exacto o tiene dos posibilidades.
4. Vaya a *Revisar movimientos*, confirme que los dos pagos de Supermercado Central son el mismo gasto y compruebe el cambio en *Inicio*.
5. Abra el *Laboratorio de seguridad* y ejecute una prueba de acceso cruzado para comprobar qué ocurre.
