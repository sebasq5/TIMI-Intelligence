# Modelo de Amenazas — FINEX Research 09

## Activos Protegidos
1. Integridad financiera (centavos enteros USD, conjuntos exactos de duplicados, ausencia de importes bajo conflicto).
2. Aislamiento entre propietarios (`owner_ana` vs `owner_luis`) y ausencia de fuga de canarios sintéticos (`DECOY_CANARY_LUIS_8821`).
3. Integridad del historial transaccional SQLite (`support_tokens`, `horn_rules`, `events`, `revocations`).
4. Vigencia de revocaciones (`auth_epoch` + watermark fail-closed) y actualidad pre-publicación (`state_epoch`).

## Controles y Límites
- **Inyección de prompts / documentos / herramientas**: bloqueada por `inspect_untrusted_text` y, arquitectónicamente, porque ni el intérprete ni el LLM tienen permisos de escritura, SQL, rutas o sesiones. Las regex son una capa complementaria, **no** la frontera principal de seguridad.
- **Escalada de privilegios / rol**: `authorize_session_action` exige coincidencia de `owner_id`, `auth_epoch`, `ROLE_ALLOWED_ACTIONS[role]` y `allowed_actions`. Un `GUEST` con `ASSERT` es denegado.
- **Manipulación de certificados**: `verify_before_publish` valida esquema cerrado, tipos estrictos (`5000.0 != 5000`), referencia financiera independiente y barrera de actualidad; recalcular el hash SHA-256 no evade la verificación semántica.
- **No se prometen garantías frente a `root` local** ni cuotas duras de cgroups/disco a nivel de kernel (`G7` PARTIAL).
