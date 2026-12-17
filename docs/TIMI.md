# Timi Personal y Lab
1. Diagnóstico inicial. 58 pruebas y 9 subpruebas superadas. Los totales provienen del libro verificado y las revisiones de Gmail. Los avisos de Gmail no siempre identifican cuentas individuales. Los extractos sí pueden disponer de una cuenta protegida.
2. Diseño. Azul tinta #081d39, azul #1256dc, verde #52ec48, blanco y fondo #f4f7fc. Tipografía del sistema, importes tabulares. [Navegación | período y fuente / flujo e importes / distribución y consejos / actividad]. Prioridad a la revisión cuando falten datos, sin curvas ficticias. El zorro acompaña cada siguiente paso.
3. Separación. / sirve Personal y /lab la demostración. El historial se guarda por usuario en un archivo independiente con versión y respaldo antes de migrar. El navegador solo recuerda tema, menú y bienvenida previa a la conexión.
4. Finanzas. Inicio y Análisis usan solo los registros del cálculo auditado. La ventana cubre tres meses hasta el día actual en Ecuador. El selector permite consultar los meses con actividad y las cuentas protegidas cuando hay extractos. Un saldo de cierre lleva fecha y nunca se usa como saldo actual. Los correos sin cuenta identificable se agrupan por entidad.
5. Movimientos. Se pueden buscar y filtrar avisos, comparar duplicados, revisar avisos incompletos y confirmar movimientos. La edición de categorías se limita a avisos confirmados o pendientes del titular. Los extractos son de solo lectura. Las decisiones requieren confirmación. Los indicadores de suscripciones proceden del análisis de recurrencia. Los presupuestos y las metas personales todavía no tienen almacenamiento operativo.
6. Asistente. Las preguntas abiertas pueden enviarse al proveedor configurado. Las respuestas se representan con elementos de texto y una gramática limitada de Markdown. Cancelar interrumpe la solicitud del navegador y descarta su respuesta. El proveedor puede terminar un cálculo que ya haya recibido. Las conversaciones se guardan por cuenta y se limitan a unos 61 kB de contenido serializado. Cuando se alcanza el límite se avisa y se retiran primero las conversaciones antiguas. Borrar conversaciones elimina la transcripción de la interfaz. El motor mantiene por separado su memoria de períodos y planes.
7. Almacenamiento. El archivo timi_ui.sqlite3 se crea junto a la base personal con acceso solo para el propietario. El esquema 1 usa una transacción y genera una copia .v0.bak si se encuentra una base anterior con contenido. Para volver a la interfaz anterior, detener el servidor y conservar el archivo separado. No hay migración del libro financiero. Para respaldar las nuevas preferencias y conversaciones, copiar el archivo con el servidor detenido y proteger la copia igual que el original.
8. Validación. Las 58 pruebas anteriores y 4 nuevas pasaron, con 9 subpruebas. Las pruebas se ejecutaron con bases temporales, sin conectar cuentas reales. En Chrome se inspeccionaron 10 vistas personales y 7 académicas en 1360 × 850 y 375 × 850 con ambos temas. Se corrigieron fondos claros en los controles oscuros de Lab. La última matriz capturó 68 vistas y la bienvenida. No detectó desbordamiento horizontal del documento. Se verificaron también el menú contraído, la búsqueda, los filtros, el historial, la regeneración, la cancelación en el navegador y el tratamiento del contenido no confiable.

## Reproducción

Usar un entorno con las dependencias del proyecto, pytest, Playwright y Google Chrome instalado en /bin/google-chrome. Desde la raíz del proyecto ejecutar los comandos siguientes.

```bash
python -m pytest -q
python -m tests.timi_browser
python -m tests.timi_lab_browser
python -m tests.test_playwright_e2e
python -c 'from tests.test_playwright_e2e import run_browser_e2e; print(run_browser_e2e(historical_only=True))'
```

La matriz genera capturas temporales. El recorrido de Gmail simula Google y usa una compra de prueba. El recorrido académico sustituye únicamente la respuesta de inferencia, ejecuta las herramientas reales del laboratorio y comprueba las trazas con P00 y P01. No se probaron proveedores externos en vivo.
