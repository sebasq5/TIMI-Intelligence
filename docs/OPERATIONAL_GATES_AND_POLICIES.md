# Matriz de Compuertas Operativas y Políticas — FINEX Personal Operational

## 1. Distinción Obligatoria de Evidencia
- **Adaptador real implementado**: `gmail_integration/client.py` (`GoogleGmailClient`), `gmail_integration/vault.py` (`EncryptedVault` AES-256-GCM), `gmail_integration/oauth.py` (`GmailOAuthManager`), `gmail_integration/sync_store.py` (`PersonalSyncStore`) y rutas `/api/personal/*` + `/oauth/callback` en `web/app.py`.
- **Prueba ejecutada**: 24/24 pruebas automatizadas PASS usando transporte HTTP Google simulado inyectado en el **mismo adaptador de producción** (`test_full_oauth_sync_4321_cents_review_delete_and_disconnect`).
- **Conexión real a Google**: **NO EJECUTADA** durante el desarrollo (por mandato explícito).
- **Autorización pendiente**: el propietario debe colocar `~/.config/finex/google_oauth_client.json` (`0600`) y aprobar el piloto personal de forma explícita.

## 2. Matriz de Compuertas (PASS / FAIL / BLOCKED)
| Gate | Estado | Evidencia / Motivo |
|---|---|---|
| **P0 Contraejemplos extractor** | **PASS** | `USD 1,234.56` -> `123456`, `2026-12-99` -> `INCOMPLETE`, `Compra rechazada` -> `REJECTED_OPERATION`, `Saldo vs Importe` -> `1000`, remitente no verificado -> `QUARANTINE`, `"hola"` -> `INFO`. |
| **P1 Identidad OAuth + AES-256-GCM + Cookies HttpOnly** | **PASS (Mock)** | `users.getProfile`, PKCE `S256`, `state` de un uso con TTL, tokens cifrados en reposo con clave externa `0600`, cookies `HttpOnly; SameSite=Lax`, demo bloqueado (`403`) en `/api/personal/*`. |
| **P2 Cliente Gmail + Cuota atómica 25** | **PASS (Mock)** | `list`/`get`/`getProfile`, MIME acotado (`<=6` profundidad, `<=256 KiB`, sin adjuntos), cuota atómica `<=25` persistente tras reinicio. |
| **P3 Exactitud financiera + Reloj Guayaquil** | **PASS** | Reloj real `America/Guayaquil`, verificación independiente de subtotales, `$43.21` (`4321` centavos) verificado antes/después de confirmar y borrar. |
| **P4 Botones reales + Desconexión/Borrado** | **PASS** | `app.js` conectado a `/api/personal/oauth/start`, `/disconnect`, `/delete_data`; `PRAGMA wal_checkpoint(TRUNCATE)`. |
| **P6 Activación real de Gmail** | **BLOCKED (Pendiente de autorización del propietario)** | Requiere archivo local `google_oauth_client.json` (`finex-ai-517519`), confirmación explícita del piloto personal y aceptación de políticas Google Limited Use / LOPDP. |

## 3. Reutilización de OAuth de `finex-ai-517519`
1. En Google Cloud Console (proyecto `finex-ai-517519`), verifique que `http://127.0.0.1:8765/oauth/callback` esté registrado como URI de redirección autorizada en su cliente OAuth 2.0 (o use cliente Desktop).
2. Guarde el JSON de credenciales en `~/.config/finex/google_oauth_client.json` con `chmod 600` (nunca dentro del repositorio ni del ZIP).
3. Inicie la aplicación con `./start_finex_web.sh`, abra `http://127.0.0.1:8765`, vaya a **Cuentas y Gmail** y presione **Conectar mi cuenta de Google**.

## 4. Políticas Google y LOPDP
- El modo prueba OAuth **no exime** del cumplimiento de *Google API Services User Data Policy* ni *Workspace Limited Use* (uso exclusivo para el propietario, prohibido transferir a terceros o entrenar modelos).
- No se declara cumplimiento jurídico certificado de la LOPDP; la demostración universitaria debe utilizar exclusivamente el **Modo Demostración** con datos sintéticos.
