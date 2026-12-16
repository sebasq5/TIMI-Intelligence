# Manual de Configuración OAuth 2.0 (Google Gmail — Solo Lectura)

## 1. Requisitos Previos
1. En Google Cloud Console, cree un proyecto personal y habilite **Gmail API**.
2. En **Pantalla de consentimiento OAuth**, seleccione uso **Externo (Modo Prueba)** y agregue únicamente su propia cuenta Gmail como usuario de prueba.
3. En **Credenciales**, cree un **ID de cliente OAuth 2.0** (Aplicación de escritorio o Web con URI de redirección `http://127.0.0.1:8765/oauth/callback`).
4. Descargue el JSON y guárdelo localmente con permisos `0600` (NUNCA dentro del repositorio ni en ZIPs):
   ```bash
   mkdir -p ~/.config/finex
   chmod 700 ~/.config/finex
   mv ~/Downloads/client_secret_*.json ~/.config/finex/google_oauth_client.json
   chmod 600 ~/.config/finex/google_oauth_client.json
   ```

## 2. Permiso Mínimo y Controles del Piloto
- **Scope exclusivo**: `https://www.googleapis.com/auth/gmail.readonly`. Cualquier otro scope es rechazado automáticamente por `GmailOAuthManager`.
- **Flujo**: OAuth 2.0 con PKCE (`S256`) y parámetro `state` vinculado al propietario.
- **Límites del piloto**: máximo 25 correos, fuentes Banco Pichincha y Deuna, sin sincronización automática, sin envío de correos brutos al LLM, revisión humana obligatoria y borrado verificable.
