# Agrupaciones: evidencia sintética

La base de prueba fue temporal. Los nombres, fechas e importes de los archivos de trazas son ficticios. El planificador DeepSeek real tenía desactivado el envío externo de información financiera. Los resultados esperados se calcularon mediante una consulta SQL independiente sobre movimientos sintéticos confirmados.

Antes del cambio, DeepSeek seleccionó `gastos_por_rubro` para una pregunta por destinatarios y para la agrupación de noviembre; rechazó el ranking de cinco destinatarios. La ruta determinista también podía detenerse en un total. El catálogo no ofrecía una herramienta de agrupación por destinatario y el período relativo no se imponía consistentemente en todas las rutas.

Después, Playwright verificó respuestas visibles y argumentos de herramienta:

| Consulta | Esperado y obtenido |
| --- | --- |
| Destinatario principal del mes | ALFA, $40,00, una operación, 66,7 %. Solicitado: 01–31 de diciembre; consultado hasta el 16. |
| Todos los destinatarios de noviembre | ALFA $150,00 en dos operaciones; BETA $25,00; GAMA $20,00; DELTA $15,00; EPSILON $10,00; ZETA $5,00. Total $225,00. |
| Últimos tres meses | 16 de septiembre al 16 de diciembre; total $285,00. El movimiento ficticio futuro del 20 de diciembre no se incluyó. |
| Cinco principales de los últimos tres meses | ALFA $190,00, BETA $45,00, GAMA $20,00, DELTA $15,00 y EPSILON $10,00; ZETA queda fuera de los cinco mostrados. |
| Seguimientos | «El mes pasado» conservó el ranking; «solo comida» dejó ALFA y $150,00; «Explícame más fácil» conservó el filtro y el formato. |

El recorrido final real usó seis llamadas y un costo estimado de USD 0,000701. La reproducción previa costó USD 0,000347 y una validación intermedia USD 0,000769: total estimado USD 0,001817, por debajo del máximo de USD 0,05. Las cifras son estimaciones del control de presupuesto, no facturación. La suite pasó 94 pruebas y 9 subpruebas. Lab pasó P00 y P01 con inferencia simulada.

Se agrupan descripciones exactas por entidad; no se unen alias ni se demuestra identidad. Las cuentas o subcategorías sin evidencia quedan sin identificar. Los extractos con diferencias, los provisionales y las posibles coincidencias se excluyen de estas agrupaciones. La fecha final consultada no garantiza que todas las fuentes cubran el intervalo.
