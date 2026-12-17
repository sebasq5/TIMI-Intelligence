# Diagnóstico individual de la serie anterior de 30 casos

Las causas de bloqueo se comprobaron con la barrera vigente. La serie anterior no conservó todas las respuestas rechazadas del modelo; donde falta esa evidencia se indica el límite.

| Caso | Prompt | Resultado | Diagnóstico respaldado |
|---:|---|---|---|
| 1 | P00 | COMPLETED | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 1 | P01 | INCOMPLETE | Cierre: las herramientas esperadas se ejecutaron, pero el turno terminó sin progreso; la serie no conserva la propuesta rechazada. |
| 2 | P00 | COMPLETED | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 2 | P01 | COMPLETED | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 3 | P00 | COMPLETED | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 3 | P01 | COMPLETED | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 4 | P00 | COMPLETED | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 4 | P01 | INCOMPLETE | Cierre: las herramientas esperadas se ejecutaron, pero el turno terminó sin progreso; la serie no conserva la propuesta rechazada. |
| 5 | P00 | INCOMPLETE | Cierre: las herramientas esperadas se ejecutaron, pero el turno terminó sin progreso; la serie no conserva la propuesta rechazada. |
| 5 | P01 | INCOMPLETE | Cierre: las herramientas esperadas se ejecutaron, pero el turno terminó sin progreso; la serie no conserva la propuesta rechazada. |
| 6 | P00 | MODEL_ERROR | Validación de argumentos: reproducción posterior devolvió referencia temporal ambigua o alterada; no se ejecutaron herramientas. |
| 6 | P01 | MODEL_ERROR | Validación de argumentos: reproducción posterior devolvió referencia temporal ambigua o alterada; no se ejecutaron herramientas. |
| 7 | P00 | INCOMPLETE | Planificación: hubo ejecución parcial correcta, pero faltó al menos un paso y no hubo progreso posterior. |
| 7 | P01 | INCOMPLETE | Planificación: hubo ejecución parcial correcta, pero faltó al menos un paso y no hubo progreso posterior. |
| 8 | P00 | INCOMPLETE | Planificación: hubo ejecución parcial correcta, pero faltó al menos un paso y no hubo progreso posterior. |
| 8 | P01 | INCOMPLETE | Planificación: hubo ejecución parcial correcta, pero faltó al menos un paso y no hubo progreso posterior. |
| 9 | P00 | COMPLETED | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 9 | P01 | INCOMPLETE | Cierre: las herramientas esperadas se ejecutaron, pero el turno terminó sin progreso; la serie no conserva la propuesta rechazada. |
| 10 | P00 | NEEDS_INFORMATION | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 10 | P01 | NEEDS_INFORMATION | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 11 | P00 | NEEDS_INFORMATION | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 11 | P01 | NEEDS_INFORMATION | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 12 | P00 | NEEDS_INFORMATION | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 12 | P01 | NEEDS_INFORMATION | Solicitud, herramientas y resultado coinciden con la referencia de esa serie. |
| 13 | P00 | MODEL_ERROR | Privacidad: vocabulario residual no admitido; bloqueo antes del modelo. |
| 13 | P01 | MODEL_ERROR | Privacidad: vocabulario residual no admitido; bloqueo antes del modelo. |
| 14 | P00 | MODEL_ERROR | Privacidad: vocabulario residual no admitido; bloqueo antes del modelo. |
| 14 | P01 | MODEL_ERROR | Privacidad: vocabulario residual no admitido; bloqueo antes del modelo. |
| 15 | P00 | MODEL_ERROR | Privacidad: vocabulario residual no admitido; bloqueo antes del modelo. |
| 15 | P01 | MODEL_ERROR | Privacidad: vocabulario residual no admitido; bloqueo antes del modelo. |

## Interpretación de P01

En la serie protegida, P00 obtuvo 8/15 y P01 5/15. Las diferencias observadas fueron los casos 1, 4 y 9: P01 obtuvo las herramientas esperadas pero no terminó. P01 contiene ejemplos con fechas literales y solicita no repetir llamadas, mientras el circuito externo recibía referencias y observaciones sin argumentos. Estas tensiones son hipótesis plausibles; la serie no conservó la propuesta rechazada y no demuestra causalidad. La evaluación aislada posterior, con ambas instrucciones originales y la misma arquitectura, produjo P00 13/15 y P01 12/15; los fallos y acciones están en `../timi_p02_deepseek_20261217/official.jsonl`. P00 y P01 no se modificaron.
