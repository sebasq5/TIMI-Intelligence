# Arquitectura

```mermaid
flowchart LR
  UI[Interfaz local] --> C[Controlador]
  C --> M[Ollama]
  M --> V[Catálogo y autorización]
  V --> D[Lecturas SQLite]
  D --> M
  V --> P[Propuesta de escritura]
  P --> UI
  UI -->|Confirmación exacta| W[Transacción SQLite]
  C --> T[Actividad NDJSON]
  C --> S[Contexto persistente acotado]
```

| Herramienta | Argumentos | Resultado |
|---|---|---|
| registrar_movimiento | fecha, tipo, categoría y centavos | Propuesta y transacción idempotente tras confirmar. |
| consultar_saldo | fecha | Saldo contable en centavos, con suma SQL cotejada en Python. |
| resumen_por_categoria | inicio y fin inclusivos | Gastos agrupados y verificación del total. |
| definir_presupuesto | mes, categoría y centavos | Propuesta de límite mensual. |
| consultar_presupuesto | mes y categoría | Límite y gasto. |
| alerta_de_exceso | mes y categoría | Exceso de gasto sobre el límite. |

Ollama recibe esquemas de herramientas y selecciona el orden. El ciclo acepta llamadas nativas o un objeto de llamada estructurado de la plantilla del modelo. Ambos formatos pasan la misma validación y quedan identificados en la traza. Hay hasta ocho rondas y doce llamadas. La cancelación es cooperativa y la llamada HTTP tiene timeout. El modo web procesa una consulta a la vez.

Se reutilizaron datos sintéticos, servidor, sesión local e interfaz de Ready. La memoria SQLite aplica una proyección mínima inspirada en FINEX-AI. El gestor PHP, el motor Horn, conciliación y N01 se mantienen separados del selector. El ciclo usa cálculos deterministas, comprobaciones de sumas y un libro SQLite separado de Gmail. [Protocolo de Ollama](https://docs.ollama.com/capabilities/tool-calling)

Una escritura propuesta requiere que el turno actual contenga importe USD, categoría y fecha o mes ISO compatibles con la propuesta. La comprobación acota autorización y no elige la herramienta. La confirmación explícita sigue siendo necesaria. La versión distribuida detiene repeticiones idénticas y reconoce sobres JSON delimitados, incluidas secuencias de objetos completos. La comparación P00/P01 mantiene la versión inicial común, anterior a esos ajustes, y la aceptación posterior de interfaz se informa aparte.

### Continuación controlada

La primera decisión usa las funciones declaradas en Ollama. Después de ejecutar el lote autorizado, el servidor presenta observaciones tipadas como datos. El modelo decide mediante un objeto cerrado si termina o solicita otra operación del catálogo. Una ronda sin resultados nuevos lleva a un cierre con el único valor permitido finish. El mensaje de continuidad se elige de un catálogo breve y los importes se presentan desde el libro. La salida de un cierre no puede ejecutar funciones. El propietario y las autorizaciones siguen fuera del control del modelo.
