# Evidencia de ejecución y límites

## Demostración y serie inicial

En una prueba Playwright, Ollama propuso registrar USD 12,34 de transporte con fecha 2026-12-13. La aplicación mostró los campos, Playwright pulsó la confirmación y SQLite devolvió un saldo contable de USD 1.237,66. Antes del registro, la referencia sintética era USD 1.250,00. La captura confirmacion.png conserva el resultado. Otro flujo Playwright recibió las observaciones de saldo y resumen por categorías en una petición compuesta.

El caso 8 del prompt P01 muestra una cadena con dependencia de estado. Ollama eligió definir el presupuesto de transporte en 7.000 centavos y después consultarlo. La segunda llamada leyó el límite persistido de 7.000 y gasto de 5.000. La ejecución expiró antes de completar el texto final, por lo que el caso cuenta como fallo estricto de tarea. La selección de herramientas y el valor de respuesta son observaciones, no un éxito agregado.

Los dos modelos Amadeus instalados devolvieron llamadas nativas en una sonda de una herramienta. La serie principal usa qwen2.5-coder:3b, que seleccionó llamadas reales mediante objetos JSON compatibles con el catálogo. Se registró como protocolo estructurado, aparte de las llamadas nativas. Ninguna selección de la serie usa un mock ni clasifica el texto para asignar una herramienta.

Los resultados de prueba expusieron repeticiones y bloques JSON no consumidos. La edición de defensa incorpora un parser acotado para dichos bloques y detención de llamadas idénticas. La serie de ambos prompts conserva el mismo binario de evaluación inicial y 34 segundos por caso; las comprobaciones adicionales con la edición final se registran separadas. No se infiere de ellas un nuevo porcentaje de éxito.

Al interrumpirse el proceso después de 29 filas, se reanudó el caso restante con la misma configuración y una base sintética nueva. Las filas ya registradas se conservaron. Esta serie queda archivada como referencia. La entrada actual del evaluador usa la ruta reforzada del panel.

Las 30 ejecuciones de la serie quedaron registradas. P00 y P01 obtuvieron 0/15 éxitos estrictos. En ambas variantes hubo observaciones financieras en nueve casos, y el tope temporal se alcanzó en nueve casos de P00 y diez de P01. En el caso 7, P00 emitió 123.400 centavos en lugar de 1.234 y P01 emitió el monto correcto; en ambos la versión inicial no ejecutó la llamada porque venía en un bloque JSON. P01 no mejoró la tasa de éxito. El cero del detector de alucinaciones de la tabla sólo significa ausencia de coincidencias en sus reglas sobre el texto final; el JSON sí registra propuestas de escritura inesperadas.

## Serie final repetida

La serie final de defensa está en results/academic/executions.jsonl; la inicial está en initial_executions.jsonl. Ambos contienen 30 filas y usan el mismo modelo y matriz de casos. El caso compuesto 6 con P01 obtuvo dos lecturas correctas y terminó con «Evidencia disponible». Los casos de defensa reproducibles son 1 (ambos prompts), 2 (P01) y 6 (P01). Las capturas de confirmación de gasto y compuesto que acompañaban la serie inicial siguen siendo evidencia histórica de interfaz. La captura panel.png se actualiza con la prueba de saldo de la versión de defensa.
