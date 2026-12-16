# Guía de Configuración de DeepSeek API (FINEX Intelligence v1.1.0)

## 1. Modelos oficiales y tarifas vigentes (consultado el 2026-12-15)
- Modelo principal recomendado: **`deepseek-flash`** (soporta function calling nativo y JSON estructurado, ventana de 1M tokens).
- Tarifas oficiales (por 1 millón de tokens, hora pico / fuera de pico):
  - `deepseek-flash`: entrada cache-miss `$0.30 / $0.15`, entrada cache-hit `$0.006 / $0.003`, salida `$1.20 / $0.60`.
  - `deepseek-v4-pro`: entrada cache-miss `$1.32 / $0.66`, entrada cache-hit `$0.044 / $0.022`, salida `$3.96 / $1.98`.

## 2. Almacenamiento seguro de la API Key
Guardar **fuera del repositorio** en `~/.config/finex/deepseek.env` con permisos `0600` (plantilla en `.env.example`):
```bash
chmod 600 ~/.config/finex/deepseek.env
```
Nunca incluir la API Key en Git, logs, capturas ni archivos ZIP.

## 3. Privacidad y control de costos
- **Egress Guard (`security/egress_guard.py`)**: bloquea credenciales, tokens OAuth y PDFs; con `FINEX_EXTERNAL_FINANCIAL_DATA_ALLOWED=false` (por defecto), redacta correos y números de 8–16 dígitos y envía solo metadatos abstractos de las observaciones (las cifras reales se renderizan localmente desde SQLite).
- **Cost Guard (`resources/cost_guard.py`)**: controla presupuestos diario (`FINEX_DAILY_BUDGET_USD`) y mensual (`FINEX_MONTHLY_BUDGET_USD`), interruptor de emergencia y registro de tokens.
- **Fallback automático**: si DeepSeek falla o se desactiva, FINEX recurre automáticamente a Ollama local (`amadeus-opencode:latest`).
