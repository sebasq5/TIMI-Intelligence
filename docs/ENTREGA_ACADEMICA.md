# Timi 1.0 · entrega académica acotada

**GO académico, NO-GO producción.** La entrega demostrable es Timi Lab con DeepSeek real y un libro sintético temporal. El circuito externo aislado solo acepta los textos sintéticos registrados en `benchmarks/academic.py` y las pruebas adicionales; no acepta texto libre ni se conecta a Gmail. La aplicación personal y la migración bancaria no se certifican para producción con esta entrega.

## Preparación

En Linux, desde la carpeta extraída:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-academico.txt
```

Configura la credencial existente de DeepSeek en el entorno o en `~/.config/finex/deepseek.env`, fuera de la carpeta del proyecto. La variable es `DEEPSEEK_API_KEY`; opcionalmente se puede configurar `DEEPSEEK_MODEL`. No incluyas la clave en el ZIP ni la pegues en consultas. La demostración usa DeepSeek exclusivamente y no necesita Ollama.

## Inicio académico aislado

```bash
.venv/bin/python -m demo.timi_lab_server
```

Abre `http://127.0.0.1:8765/lab`. El servidor crea sus bases y su configuración de Gmail inexistente en un directorio temporal. Selecciona P02 para la demostración; P00 y P01 permanecen disponibles como referencias históricas. Véase `docs/DEMO_SCRIPT.md` para los textos sintéticos exactos y la confirmación de una escritura.

Para probar sin abrir la aplicación personal:

```bash
.venv/bin/python -m pytest -q
PYTHONPATH=. .venv/bin/python tests/timi_p02_real_browser.py
PYTHONPATH=. .venv/bin/python tests/timi_synthetic_memory_real.py
```

Las dos últimas pruebas requieren DeepSeek real, crean bases temporales sintéticas y consumen presupuesto de API. La prueba de navegador requiere Playwright y un navegador Chromium compatible.

## Evidencia y límites

La evaluación emparejada usó DeepSeek real, temperatura cero, los 15 casos oficiales por prompt y un libro nuevo por ejecución. P00 obtuvo 14/15, P01 13/15 y P02 15/15 en la serie final; en cuatro consultas adicionales P02 obtuvo 3/4. El caso adicional fallido no ejecutó herramientas, pero terminó incompleto. No se infiere precisión universal ni ausencia general de alucinaciones. `results/academic/timi_p02_cierre_20261217/` contiene métricas, trazas, SQL y limitaciones; la serie anterior y P00/P01 originales se conservan.

El adaptador sintético está separado de la aplicación personal, valida un conjunto fijo de textos y contexto de demostración y mantiene activo el Egress Guard. La aplicación personal usa su barrera estricta propia y puede bloquear consultas que no pueda abstraer con seguridad. No se ha aprobado su cobertura completa, la vinculación de todas las entidades, la reconciliación bancaria ni la producción general. No uses datos personales en la demostración académica.

## Rúbrica y evidencia de la entrega

La evaluación docente no está decidida. Esta matriz identifica evidencia disponible, no asigna puntos:

| Criterio | Evidencia y alcance |
|---|---|
| Agente y herramientas | `official.jsonl` registra decisiones reales de DeepSeek; `navegador_real.log` muestra una solicitud compuesta con confirmación. |
| Herramientas financieras | Registro de movimientos, saldo, resumen por categoría, presupuestos y alertas en las trazas oficiales y pruebas; el libro es sintético. |
| Persistencia, memoria y errores | Pruebas de SQLite, validación y aislamiento; `memoria_real.log` comprueba un seguimiento sintético tras reinstanciar el agente. |
| Ingeniería de prompts | P00, P01 y P02 y su comparación en `INFORME.md`; los prompts anteriores y resultados desfavorables se conservan. |
| Evaluación | 15 casos por prompt en la serie final, métricas y SQL independiente; cuatro casos adicionales para P02, con un fallo. |
| Defensa | `docs/DEMO_SCRIPT.md`, rúbrica y material histórico. La hoja y las firmas requieren intervención del equipo y docente. |

La aplicación personal está configurada para usar DeepSeek sin proveedor local alternativo. Hay una validación real previa de doce turnos en navegador con datos sintéticos (`results/academic/timi_deepseek_privacidad/VALIDACION.md`); no se verificó aquí contra datos personales ni se certifica su cobertura. Las rutas deterministas no necesitan inferencia. Las etiquetas previas de Ollama se corrigieron en Timi Lab; las referencias históricas académicas se conservan.
