# Privacidad, Cumplimiento y Activación Controlada — FINEX Personal

## 1. Marco de Referencia
- **Google API Services User Data Policy & Limited Use**:
  - Uso limitado exclusivamente a proporcionar al propietario la funcionalidad visible de organización financiera personal.
  - Prohibido transferir datos de Gmail a terceros, usarlos para publicidad o entrenar modelos de IA/ML generalizados.
  - `gmail.readonly` es un scope restringido; el uso en **Modo Prueba** para la propia cuenta del propietario evita verificación pública, pero no autoriza distribución comercial ni uso académico con correos reales sin base jurídica adicional.
- **LOPDP de Ecuador (Art. 66.19 Constitución / LOPDP)**:
  - Minimización: se extraen únicamente campos financieros necesarios (fecha, importe en centavos, moneda, comercio, entidad, referencia y hash SHA-256 de procedencia).
  - Conservación y eliminación: almacenamiento local en SQLite con borrado verificable (`POST /api/gmail/delete_data`) y desconexión/revocación (`POST /api/gmail/disconnect`).
  - **No se declara cumplimiento legal certificado**; la finalidad académica con correos reales permanece bloqueada (utilizar el modo demostración sintético para la universidad).

## 2. Bloqueos Pendientes Antes de Importar Correos Reales
1. Colocar el archivo local `~/.config/finex/google_oauth_client.json` (permisos `0600`).
2. Confirmación explícita del propietario en la pantalla *Cuentas y Gmail* aceptando el alcance piloto (máx. 25 correos, solo lectura, Banco Pichincha y Deuna, sin sincronización automática).
3. Revisión humana individual de cada movimiento extraído antes de marcarlo como `CONFIRMED`.
