# Referencias opacas: evaluación académica parcial

Las 30 entradas oficiales se intentaron con el mismo DeepSeek, temperatura cero, referencia temporal, límites e inicialización sintética independiente. La barrera bloqueó tres casos por prompt antes de la API; por ello **solo 12 de 15 casos por prompt fueron ejecutados con el modelo real**. No se presenta esta serie como 30 inferencias reales.

| Métrica | P00 | P01 |
|---|---:|---:|
| Casos oficiales intentados | 15 | 15 |
| Casos que llegaron a DeepSeek | 12 | 12 |
| Éxitos integrales sobre los 15 | 8 | 3 |
| Llamadas de herramienta correctas / ejecutadas | 9/9 | 9/9 |
| Iteraciones medias sobre 15 intentos | 1,27 | 1,27 |
| Mediana en casos con API | 2,12 s | 2,19 s |
| Tokens de entrada / salida | 19.619 / 981 | 25.694 / 1.225 |
| Alucinaciones monetarias detectadas | 0 | 0 |
| Coste estimado | USD 0,002745 | USD 0,003484 |

La precisión de herramientas es condicional a las llamadas efectivamente ejecutadas y no mide cobertura. La detección de alucinaciones solo compara importes visibles con resultados de herramientas; no demuestra ausencia general de errores. Los casos bloqueados cuentan como no exitosos. Cada libro se verificó por SQL independiente antes de ejecutar. Las trazas completas y métricas están en `executions.jsonl` y `metrics.json`.

Una prueba separada en navegador con DeepSeek real y movimientos sintéticos pasó trece turnos, incluido un importe absoluto de simulación y un porcentaje. El total de esa ejecución fue USD 0,001821 estimados en trece llamadas; véase `navegador_sintetico.log`. La suma estimada de las evaluaciones de esta tarea fue USD 0,027835, inferior a USD 0,05.

El registro opaco es efímero, aleatorio y delimitado por propietario y solicitud. La integración actual cubre fechas ISO, meses, importes explícitos y porcentajes, con restauración por campo y rechazo de referencias inventadas, de otro ámbito, alteradas o ambiguas. Las referencias para identidades y categorías privadas todavía no están integradas en la ruta de consultas. El filtro residual sigue bloqueando cuentas, fuentes, comercios y destinatarios; además faltan comparaciones, orden por frecuencia y la validación general de recomendaciones. No se prueba anonimización completa. La decisión es NO-GO académico y NO-GO producción; no se reinició Timi ni se generó ZIP definitivo.
