# Evaluación académica Timi · cierre acotado

## Alcance y condiciones

GO académico para un laboratorio aislado de casos sintéticos registrados; NO-GO para producción y para el libro personal. El adaptador de evaluación solo admite las consultas y contextos sintéticos enumerados, verifica herramientas y metadatos, usa Egress Guard y no recibe la base personal. DeepSeek fue el único proveedor; temperatura cero, fecha de referencia sintética 2026-12-13, cuatro iteraciones como máximo, ocho herramientas, 35 segundos y una base nueva por caso. En la serie final hubo actividad de otras dos pruebas sintéticas simultáneas durante parte de la ejecución, por lo que las latencias son orientativas. No se calculó significancia estadística.

| Prompt | Éxito integral | Casos con DeepSeek | Herramientas y argumentos coincidentes / llamadas | Iteraciones medias | Mediana | Tokens entrada / salida | Coste estimado |
|---|---:|---:|---:|---:|---:|---:|---:|
| P00 original | 14/15 | 15/15 | 13/13 | 2,00 | 1,703 s | 27.718 / 1.176 | USD 0,003218 |
| P01 original | 13/15 | 15/15 | 12/12 | 2,00 | 1,554 s | 37.134 / 1.241 | USD 0,003412 |
| P02 | 15/15 | 15/15 | 13/13 | 1,73 | 2,233 s | 31.302 / 902 | USD 0,002645 |

La precisión de herramientas es condicional a las llamadas registradas y no representa cobertura. El criterio integral exige estado, herramientas y argumentos esperados, campos financieros esperados, coherencia y comprobación SQL independiente; para casos sin herramientas también verifica el texto de aclaración o rechazo. Se detectaron cero importes visibles sin respaldo; el detector es parcial y no demuestra ausencia general de alucinaciones. En la serie final se registraron 86 llamadas y USD 0,009275 estimados. `official.jsonl` contiene todas las decisiones, trazas y puntuaciones y `metrics.json` los agregados.

## Casos adicionales y resultados desfavorables

En cuatro consultas sintéticas no incluidas en los 15 casos, P02 acertó 3/4. La solicitud negativa «No registres ningún movimiento» terminó INCOMPLETE sin ejecutar herramientas, en lugar de devolver OUT_OF_SCOPE. Las salidas de los tres prompts están en `holdout.jsonl`; se conserva la primera serie en `../timi_p02_deepseek_20261217/`. La evaluación del prompt no garantiza respuesta correcta para textos arbitrarios.

La prueba real de navegador `navegador_real.log` recorrió P00, P01 y P02, y confirmó manualmente una escritura sintética compuesta; el saldo posterior se comprobó mediante SQL. `ingreso_real.log` registra un ingreso sintético y SQL independiente. `memoria_real.log` comprueba un seguimiento tras reinstanciar el agente y aislamiento por propietario. Se conserva también `memoria_intento_fallido.log`: antes del replanteamiento acotado un seguimiento ejecutó correctamente la lectura, pero el modelo la repitió y no cerró. El cambio posterior solicita al modelo replantear una repetición sin ejecutar la herramienta de nuevo.

## Diagnóstico anterior

`DIAGNOSTICO_30.md` analiza cada uno de los treinta intentos de la serie protegida anterior; seis se bloquearon antes del modelo. El caso 6 se reprodujo en `caso6_privacidad.log`: la vinculación temporal rechazó la solicitud como ambigua o alterada. La serie anterior no conservó todas las propuestas del modelo, por lo que no permite atribuir con certeza cada fallo de cierre a una instrucción concreta. P00 y P01 originales no se modificaron; P02 explicita el orden de decisiones y el cierre con observaciones sin cifras.

## Presupuesto y privacidad

Los resúmenes disponibles de las series oficiales, consultas adicionales, navegador, memoria, ingreso y diagnósticos suman al menos USD 0,025472 estimados. Algunos intentos fallidos no conservaron su resumen de gasto y las pruebas usaron controles temporales separados: no se puede reconstruir el total exacto ni demostrar retrospectivamente un límite agregado rígido de USD 0,05. No se realizaron más llamadas después del cierre de pruebas. El coste es estimado, no facturación.

No se modificó la base personal, no se conectó Gmail y no se enviaron datos financieros personales. La aplicación personal mantiene su barrera estricta y sus limitaciones; no debe confundirse la evaluación sintética con una certificación de producción. La migración bancaria sigue en NO-GO.
