# Revisión del ciclo para la defensa

La serie inicial terminó con 19 timeouts y 0/15 éxitos estrictos por prompt. Los diagnósticos posteriores detectaron llamadas repetidas, llamadas adicionales que excedían una solicitud simple y una frase que confundía centavos con dólares. Esas sondas se guardaron aparte de la serie final.

En la versión final, Ollama elige la primera llamada o un lote de funciones independientes. Después recibe las observaciones y devuelve una decisión JSON cerrada de terminar o pedir funciones pendientes. El servidor suprime repeticiones por huella de herramienta y argumentos. Cuando una ronda deja de aportar resultados, el cierre ya no admite llamadas. El esquema exige elegir un mensaje de estado enumerado. El servidor retiene cualquier cifra que aparezca en texto libre. Los importes obligatorios se muestran desde las observaciones calculadas en el libro y quedan disponibles aunque falle la prosa. No se otorga éxito estricto a un turno con timeout, salida truncada o una frase numérica retenida.

Ambos prompts usan el mismo modelo local, catálogo, temperatura, límite de 88 segundos, hasta ocho turnos y hasta doce llamadas por solicitud. Las nuevas corridas empiezan con una base sintética independiente y las mismas referencias de intención, herramienta e importes. La comparación histórica incluye tanto cambios de ciclo como un plazo diferente y una verificación más estricta de la prosa. Las pruebas simuladas del transporte verifican errores y bloqueo; los resultados comparativos proceden de Ollama real.

Gmail real, piloto personal y uso operativo permanecen en NO-GO.

## Resultados de la versión para defensa

Las 30 ejecuciones reales cubrieron los mismos 15 casos con ambos prompts. Hubo cero timeouts y cero llamadas idénticas ejecutadas más de una vez dentro de una petición. La serie inicial tuvo 19 timeouts y seis ejecuciones repetidas. En la nueva serie el modelo no produjo candidatos idénticos que requirieran el bloqueo; la supresión se comprobó mediante una prueba de regresión con una repetición explícita.

P00 obtuvo 6/15 trazas correctas con turno concluido y 1/15 éxitos integrales. P01 obtuvo 5/15 y 3/15, respectivamente. Los tres casos de éxito integral de P01 fueron saldo, categorías y el pedido compuesto de saldo más categorías. Tres respuestas P00 fallaron durante la fase de modelo. Los restantes fallos incluyen selección de una herramienta distinta y cierres como «No pude completar la solicitud» pese a contar con una observación correcta. La latencia media bajó a 19,06 s con P00 y 17,60 s con P01. No se extrapolan estos resultados fuera de este conjunto.
