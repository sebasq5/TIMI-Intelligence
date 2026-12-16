# Cierre académico de FINEX Intelligence

## Inventario y respaldo

Se verificó con SHA-256 un respaldo completo del destino antes de editar. Se mantiene fuera de la entrega por su posible contenido local. La rama Ready contenía servidor Python, interfaz, datasets, OAuth, referencia independiente y almacenamiento de creencias. FINEX-AI documenta memoria 6B–6C y N01 como referencia experimental. Los árboles Secure MVP, Knowledge Lab, Intelligence Core y Web UX contienen implementaciones y contratos de investigación que informan los límites, pero la entrega ejecuta los módulos de la rama Ready. Evitar duplicarlos conserva una sola interfaz y un circuito verificable.

## Reproducción

Desde la raíz ejecuta python3 -m web.app --db /tmp/finex-defensa/demo.sqlite3 con un directorio exclusivo para la demostración. En la configuración de demostración selecciona «FINEX Intelligence · Ollama» y abre Asistente. El modo conserva cuentas de demostración. El selector depende del modelo instalado en Ollama y sin disponibilidad local devuelve error o timeout en la traza. Corrobora el saldo y los gastos en las observaciones de herramientas. Para escribir, revisa y confirma cada propuesta.

El evaluador se ejecuta mediante python3 -m benchmarks.academic y agrega resultados mediante python3 -m benchmarks.report_academic. El script tests/academic_playwright.cjs admite FINEX_TEST_URL y FINEX_PLAYWRIGHT_MODULE y una opción --real. Las comprobaciones del libro corren con python3 -m unittest tests.test_academic.

## Decisiones

- **Académico** — apto para demostrar el ciclo con los casos confirmados. NO-GO para declarar cumplimiento completo. La serie final obtuvo 1/15 y 3/15 éxitos integrales para P00 y P01. La matriz usa la rúbrica oficial y deja abierta la calificación docente.
- **Piloto personal** — NO-GO. Sin autorización ni verificación de Gmail real.
- **Operativo** — NO-GO. Sólo sandbox sintético local.

N01, motor Horn, revisión de creencias y conciliación siguen como componentes separados de referencia. La entrega integra el ciclo de herramientas, memoria mínima persistente, presupuesto y escrituras confirmadas en el libro académico. Las herramientas de Gmail, transferencias y CSV no forman parte del catálogo de Ollama.
