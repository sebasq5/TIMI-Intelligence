# TIMI Intelligence · Timi

**Asistente financiero personal con ejecución local, cálculo determinista en centavos, verificación contable independiente y evaluación académica reproducible.**

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/sebasq5/TIMI-Intelligence/blob/master/TIMI_Intelligence_FINAL.ipynb)

> **Acceso al notebook:** el repositorio es público. El botón **Open in Colab** abre el notebook directamente y la primera celda descarga el repositorio e instala las dependencias. La API Key de DeepSeek se solicita con `getpass` o se toma de `DEEPSEEK_API_KEY` sin mostrarse.

Timi es el asistente financiero de Aivra Digital. Combina una aplicación web local para finanzas personales con un laboratorio académico aislado sobre libros sintéticos. El proyecto prioriza la privacidad: los cálculos financieros se realizan localmente, la integración con Gmail es de solo lectura y el proveedor de inferencia recibe únicamente la información mínima permitida por la barrera de salida.

> **Estado de la entrega:** **GO académico acotado** al laboratorio sintético aislado con DeepSeek real. **NO-GO para producción y para la migración de datos financieros reales.** Véanse [Entrega académica](docs/ENTREGA_ACADEMICA.md) y [Limitaciones](#limitaciones-reales).

### Notebook de explicación técnica

`TIMI_Intelligence_FINAL.ipynb` es el notebook académico definitivo para la rúbrica RDA 3 (también actualizado en `TIMI_Intelligence_Explicacion_Tecnica.ipynb`). Incluye conexión real con DeepSeek mediante `getpass`, comportamiento del agente con Function Calling, herramientas financieras, persistencia SQLite, memoria, manejo de errores, ingeniería de prompts P00/P01/P02, evaluación de eficiencia con métricas recalculadas, gráficas Matplotlib y chat interactivo con confirmación de escrituras. La primera celda descarga el repositorio e instala las dependencias; la clave se solicita con `getpass` o se toma de `DEEPSEEK_API_KEY` sin mostrarse. Su ejecución completa fue validada con DeepSeek real en un entorno local limpio y en el proyecto; no se probó dentro de la interfaz web de Google Colab.

---

## Tabla de contenidos

1. [Arquitectura](#arquitectura)
2. [Funcionalidades](#funcionalidades)
3. [Tecnologías](#tecnologías)
4. [Estructura del repositorio](#estructura-del-repositorio)
5. [Instalación](#instalación)
6. [Ejecución](#ejecución)
7. [Pruebas](#pruebas)
8. [Resultados y benchmarks](#resultados-y-benchmarks)
9. [Seguridad y privacidad](#seguridad-y-privacidad)
10. [Limitaciones reales](#limitaciones-reales)
11. [Documentación](#documentación)

---

## Arquitectura

Timi separa tres planos: interfaz y sesiones, motores financieros deterministas y agentes de inferencia con controles de privacidad.

```text
Navegador local (127.0.0.1:8765)
        │
        ▼
Servidor HTTP · Python stdlib (web/app.py · ThreadingHTTPServer)
        │
        ├── Timi Personal (/): sesiones aisladas por usuario, dashboard,
        │   movimientos, revisión masiva, cuentas/Gmail y configuración
        │
        ├── Timi Lab (/lab): laboratorio académico sintético temporal
        │   con prompts P00/P01/P02 y adaptador SyntheticDeepSeek
        │
        ├── Agentes (agent/)
        │   ├── personal_agent.py / narrative.py / conversation.py
        │   ├── academic.py (ciclo de herramientas y confirmaciones)
        │   ├── providers.py (DeepSeek; Ollama desactivado)
        │   └── server.py + resources/supervisor.py (worker aislado con plazo)
        │
        ├── Motor financiero (finance/)
        │   ├── canonical.py · proyección canónica de movimientos
        │   ├── personal_intelligence.py · consultas SQLite + Horn
        │   ├── engine.py · cálculo exacto en centavos enteros
        │   ├── habits.py · patrones, recurrencia, horas y pequeños gastos
        │   ├── grouped_expenses.py · agrupaciones exactas por dimensión
        │   ├── semantic_query.py · contrato acotado de consultas
        │   └── local_insights.py · explicaciones locales
        │
        ├── Documentos y Gmail (gmail_integration/)
        │   ├── oauth.py + vault.py · OAuth 2.0 PKCE y vault AES-256-GCM
        │   ├── client.py · Gmail REST gmail.readonly
        │   ├── extractor.py · extracción determinista de avisos
        │   ├── statement_verifier.py · estados de cuenta PDF en memoria
        │   ├── historical_sync.py · sincronización paginada reanudable
        │   ├── sync_store.py · cuarentena, revisión y transiciones estrictas
        │   └── category_rules.py · reglas locales reversibles
        │
        ├── Seguridad (security/)
        │   ├── egress_guard.py · guardia de salida LOPDP
        │   ├── strict_egress.py + opaque_refs.py · abstracción y referencias opacas
        │   ├── entity_spans.py · delimitación de entidades
        │   ├── private_lexicon.py · diccionario local de entidades privadas
        │   └── guards.py · validación de entradas y roles
        │
        ├── Conocimiento y verificación
        │   ├── knowledge/horn_closure.py · cierre positivo de Horn (A0)
        │   ├── contracts/types.py · contratos y estados explícitos
        │   ├── verification/verifier.py · verificador independiente
        │   └── reference/ · implementaciones de referencia independientes
        │
        └── Persistencia local (SQLite)
            ├── storage/sqlite_store.py · libro transaccional y Horn
            ├── storage/personal_memory.py · memoria por propietario
            ├── web/personal_ui.py · preferencias y conversaciones
            └── resources/cost_guard.py · presupuesto de API persistente
```

### Principios de diseño

- **Cálculo exacto:** los importes se manejan como centavos enteros; las consultas financieras se verifican con SQL y con el cierre de Horn.
- **Evidencia y estado explícitos:** los resultados distinguen hechos, inferencias, recomendaciones y limitaciones. Los registros provisionales, incompletos o en cuarentena no entran en los totales confirmados.
- **Privacidad por diseño:** las bases, tokens y claves viven fuera del repositorio; el envío externo se filtra con `EgressGuard` y la ruta estricta de referencias opacas.
- **Supervisión local:** las operaciones sensibles se ejecutan en un worker supervisado con plazo y entorno limitado.

---

## Funcionalidades

### Timi Personal

- **Dashboard y análisis local:** ingresos, gastos, flujo neto, categorías, agrupaciones por comercio/destinatario, hábitos, posibles suscripciones y recomendaciones condicionadas calculadas localmente.
- **Movimientos y revisión:** búsqueda, filtros, detección de duplicados candidatos, estados de verificación, revisión individual y masiva, edición de categorías con registro y reversión.
- **Integración Gmail opcional (solo lectura):** OAuth 2.0 PKCE con scope `gmail.readonly`, token cifrado con AES-256-GCM, cuota piloto configurable, consentimiento explícito, cuarentena de remitentes no verificados y borrado verificable.
- **Estados de cuenta PDF:** extracción en memoria con `pdftotext`, verificación de `Saldo final = Saldo inicial + Créditos + Interés - Débitos`, continuidad entre cortes y enlaces de conciliación sin doble conteo.
- **Agente conversacional:** respuestas en niveles sencillo/detallado/técnico, seguimientos con memoria por usuario, aclaraciones de período y categoría, confirmaciones manuales antes de escribir y cancelación desde el navegador.
- **Privacidad estricta:** abstracción de fechas, porcentajes e importes; referencias opacas con vencimiento; bloqueo de datos que no puedan protegerse con seguridad antes de una llamada externa.
- **Sesiones y preferencias locales:** sesiones por usuario con cookie `HttpOnly`, tema claro/oscuro, conversaciones acotadas y respaldo previo a migraciones de UI.

### Timi Lab académico

- Libro sintético temporal con dos propietarios de demostración.
- Agente académico con seis herramientas financieras, confirmación manual de escrituras y trazas auditables.
- Adaptador `SyntheticDeepSeek` que solo acepta textos y contextos sintéticos registrados; rechaza texto libre y no se conecta a Gmail.
- Prompts P00, P01 y P02 con evaluación emparejada, SQL independiente y métricas reproducibles.
- Presupuesto de API temporal y salida financiera externa deshabilitada.

---

## Tecnologías

| Área | Tecnología |
|---|---|
| Backend | Python 3.12 / 3.13, `http.server.ThreadingHTTPServer` |
| Frontend | HTML5, CSS y JavaScript vanilla (sin bundler) |
| Persistencia | SQLite (stdlib `sqlite3`) |
| Criptografía | `cryptography` AES-256-GCM para el vault OAuth |
| PDF | Poppler `pdftotext` |
| LLM | DeepSeek API (`deepseek-flash`, temperatura 0 en evaluación); Ollama desactivado en código |
| Gmail | REST API con OAuth 2.0 PKCE, scope `gmail.readonly` |
| Pruebas | `pytest`, `unittest`, Playwright (Python y Node/Chrome) |
| Empaquetado | Scripts Python de verificación y suma SHA-256 |

---

## Estructura del repositorio

```text
TIMI-Intelligence/
├── agent/                 # Agentes personal y académico, proveedores, narrativa
├── benchmarks/            # Evaluaciones sintéticas y scripts de métricas
├── contracts/             # Tipos y contratos compartidos
├── demo/                  # Timi Lab académico y demostración sintética
├── docs/                  # Arquitectura, entrega, privacidad, guion y rúbrica
├── finance/               # Motor canónico, hábitos, agrupaciones y consultas
├── gmail_integration/     # OAuth, vault, cliente Gmail, extractor y sync
├── knowledge/             # Cierre positivo de Horn
├── reference/             # Implementaciones independientes de referencia
├── resources/             # CostGuard, supervisor y worker aislado
├── results/               # Evidencias y métricas sintéticas versionadas
├── scripts/               # Empaquetado sanitizado
├── security/              # Guards, egress estricto, referencias opacas
├── storage/               # SQLite y memoria personal
├── tests/                 # Suite Python y recorridos de navegador
├── verification/          # Verificador independiente y migración estable
├── web/                   # Servidor HTTP y frontend estático
├── .env.example           # Plantilla sin secretos
└── requirements-academico.txt
```

> Los directorios `data/`, `dist/`, `.venv/` y los archivos de credenciales están excluidos mediante `.gitignore`.

---

## Instalación

Requisitos: Python 3.12 o superior, `pip`, y opcionalmente `pdftotext` (Poppler) para estados de cuenta PDF y Chrome/Chromium para pruebas de navegador.

```bash
git clone <URL-del-repositorio-privado>
cd TIMI-Intelligence
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-academico.txt
```

En Debian/Ubuntu, para navegador y PDF:

```bash
sudo apt-get install -y poppler-utils chromium
```

### Configuración de la clave de DeepSeek

La clave **no** se guarda en el repositorio. Configúrala en el entorno o en un archivo externo con permisos restringidos:

```bash
mkdir -p ~/.config/finex
chmod 700 ~/.config/finex
cat > ~/.config/finex/deepseek.env <<'EOF'
DEEPSEEK_API_KEY=tu_clave_aqui
DEEPSEEK_MODEL=deepseek-flash
EOF
chmod 600 ~/.config/finex/deepseek.env
```

Consulta `.env.example` para las variables disponibles. Para Gmail, sigue [docs/OAUTH_SETUP.md](docs/OAUTH_SETUP.md) y coloca las credenciales OAuth fuera del proyecto (`~/.config/finex/google_oauth_client.json`).

---

## Ejecución

### 1. Timi Lab académico aislado (demostración recomendada)

Crea un libro sintético temporal y no abre la base personal:

```bash
.venv/bin/python -m demo.timi_lab_server
```

Abre `http://127.0.0.1:8765/lab` y sigue [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md). El directorio temporal se elimina al detener el proceso.

### 2. Timi Personal local

```bash
./start_finex_web.sh
# Abrir http://127.0.0.1:8765
```

La aplicación crea sus bases locales en `data/` (excluido de Git). La ruta `/lab` abre el laboratorio sintético dentro del mismo servidor. No uses datos personales en la demostración académica.

### 3. Demostración sintética sin navegador

```bash
.venv/bin/python -m demo.timi_academico --headless --smoke
```

---

## Pruebas

Suite Python completa (sin llamadas externas en las pruebas simuladas):

```bash
.venv/bin/python -m pytest -q
```

Resultado verificado en esta preparación:

```text
144 passed, 9 subtests passed
```

Recorrido de navegador sintético:

```bash
.venv/bin/python -m tests.timi_browser
# OK 69
```

Otras pruebas de navegador y evaluaciones reales requieren Chrome/Playwright y, cuando se indique, clave de DeepSeek y presupuesto de API. Consulta [docs/TIMI.md](docs/TIMI.md) y [docs/ENTREGA_ACADEMICA.md](docs/ENTREGA_ACADEMICA.md).

---

## Resultados y benchmarks

Las cifras siguientes provienen de archivos registrados en `results/` y de evaluaciones con libros sintéticos temporales. **No son una estimación de precisión universal.**

### Evaluación académica aislada (DeepSeek real, temperatura 0)

Serie final registrada en `results/academic/timi_p02_cierre_20261217/`:

| Prompt | Éxito integral | Herramientas y argumentos correctos / llamadas | Iteraciones medias | Mediana | Tokens entrada / salida | Coste estimado |
|---|---:|---:|---:|---:|---:|---:|
| P00 | 14/15 | 13/13 | 2,00 | 1,703 s | 27.718 / 1.176 | USD 0,003218 |
| P01 | 13/15 | 12/12 | 2,00 | 1,554 s | 37.134 / 1.241 | USD 0,003412 |
| P02 | 15/15 | 13/13 | 1,73 | 2,233 s | 31.302 / 902 | USD 0,002645 |

- Casos adicionales fuera de los 15 oficiales: **P02 obtuvo 3/4**; el caso negativo fallido terminó `INCOMPLETE` sin ejecutar herramientas.
- La precisión de herramientas es condicional a las llamadas ejecutadas y no mide cobertura.
- Se detectaron cero importes visibles sin respaldo con un detector parcial; esto no demuestra ausencia general de alucinaciones.
- Las latencias son orientativas: durante parte de la serie hubo otras pruebas sintéticas concurrentes.
- Coste estimado de la serie oficial: **USD 0,009275** (estimación del control de presupuesto, no facturación). El resumen disponible de todas las pruebas de cierre suma al menos USD 0,025472 estimados.

### Aceptación v1.1.0 (registro `results/v110_acceptance_summary.json`)

- **40/40 casos** (100 %) en la suite registrada, con DeepSeek `deepseek-flash`.
- Distribución: simple 8/8, temporal 7/7, compuesto 7/7, multietapa 5/5, ambiguo 5/5, seguridad 8/8.
- Latencia mediana: **1.188 ms**; p95: **1.438 ms**.
- Coste estimado registrado: **USD 0,004565** para 40 llamadas.

### Verificación de esta preparación

- `pytest`: **144 pruebas y 9 subpruebas aprobadas**.
- Navegador sintético (`tests.timi_browser`): **OK 69**.
- Auditoría de secretos y datos personales sobre el árbol y el historial Git: sin credenciales reales, tokens, claves privadas ni información financiera personal en el contenido publicado.

---

## Seguridad y privacidad

- **Secretos fuera del repositorio:** `.gitignore` excluye `.env`, tokens OAuth, claves API, bases personales, respaldos, correos exportados y claves de cifrado.
- **Bóveda OAuth:** los tokens se cifran con AES-256-GCM y se guardan en `data/oauth_tokens/` con permisos restringidos, fuera de Git.
- **Solo lectura en Gmail:** scope único `gmail.readonly`, consentimiento explícito, cuota piloto y ningún envío de correo.
- **Sin datos personales al proveedor LLM:** `EgressGuard` y la ruta estricta bloquean o abstraen la información antes de salir; las pruebas con datos sintéticos verifican que nombres, cuentas, importes y correos no lleguen al transporte.
- **Confirmación humana:** las escrituras requieren confirmación explícita; el estado `QUARANTINE`/`INCOMPLETE` no se convierte automáticamente en confirmado.
- **Presupuesto y plazos:** `CostGuard` limita el gasto estimado de API; el supervisor aplica deadlines y entorno aislado.
- **Base original intacta:** la migración y conciliación de datos reales permanece en **NO-GO** y fuera del alcance de esta publicación.

---

## Limitaciones reales

- **NO-GO producción:** Timi Personal no está certificado para uso productivo ni para migrar la base financiera real.
- **Laboratorio académico acotado:** el adaptador `SyntheticDeepSeek` solo acepta textos y contextos sintéticos pre-registrados; no es un asistente de texto libre ni demuestra cobertura general.
- **Privacidad estricta limitante:** algunas consultas legítimas con cuentas, fuentes, comercios, destinatarios, importes absolutos o combinaciones de filtros pueden bloquearse si no pueden abstraerse con seguridad.
- **Evaluación pequeña:** 15 casos por prompt y 4 adicionales no permiten afirmar precisión universal ni ausencia general de alucinaciones; no se calculó significancia estadística.
- **Dependencia de DeepSeek:** se requiere clave y conectividad para las rutas de inferencia; Ollama y el fallback local están desactivados en el código actual.
- **Cobertura lingüística parcial:** el intérprete local y el contrato semántico no cubren todas las variantes, alias, comparaciones, orden por frecuencia o cambios de tema.
- **Hábitos y suscripciones:** son pistas o hipótesis basadas en patrones observados, no confirmaciones contractuales; no se midieron precisión ni impacto de ahorro.
- **Presupuestos y metas personales:** no tienen almacenamiento operativo completo en esta entrega.
- **Costes estimados:** los importes de API son estimaciones del control de presupuesto, no facturación del proveedor.
- **Cumplimiento legal:** no se declara cumplimiento legal certificado; el uso académico con correos reales está bloqueado y se recomienda el modo sintético.

---

## Documentación

- [Entrega académica y alcance](docs/ENTREGA_ACADEMICA.md)
- [Guion de demostración](docs/DEMO_SCRIPT.md)
- [Registro de implementación y validación Timi](docs/TIMI.md)
- [Arquitectura](docs/ARCHITECTURE.md)
- [Privacidad y cumplimiento](docs/PRIVACY_AND_COMPLIANCE.md)
- [Modelo de amenazas](docs/THREAT_MODEL.md)
- [Configuración OAuth de Gmail](docs/OAUTH_SETUP.md)
- [Configuración de DeepSeek](docs/DEEPSEEK_SETUP.md)
- [Manual de usuario](docs/USER_MANUAL.md)
- [Rúbrica académica](docs/academic/RUBRICA.md)
- [Estado de verificación](docs/EXECUTION_PROGRESS.md)

---

**Timi · Aivra Digital** — Proyecto académico con foco en privacidad, verificación contable y reproducibilidad.
