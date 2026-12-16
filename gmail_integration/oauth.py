"""Real OAuth 2.0 PKCE + AES-256-GCM Encrypted Token Store + Profile Verification (P1)."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gmail_integration.client import GoogleGmailClient, READONLY_SCOPE
from gmail_integration.vault import EncryptedVault

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
MAX_PILOT_MESSAGES = 25
ALLOWED_PILOT_SOURCES = frozenset({"banco_pichincha", "deuna"})
STATE_TTL_S = 600


class OAuthStateError(PermissionError):
    """Raised on OAuth state mismatch, expiration, invalid scope, or missing credentials."""


class PilotPolicyError(PermissionError):
    """Raised when a pilot import violates the 25-message, source, or explicit-consent gate."""


@dataclass(frozen=True, slots=True)
class PilotAuthorization:
    owner_id: str
    authorized: bool
    readonly_confirmed: bool
    sources: tuple[str, ...]
    max_messages: int
    auto_sync: bool = False
    raw_gmail_to_llm: bool = False


class GmailOAuthManager:
    def __init__(
        self,
        token_dir: str | Path,
        config_path: str | Path | None = None,
        vault: EncryptedVault | None = None,
        client: GoogleGmailClient | None = None,
    ) -> None:
        self.token_dir = Path(token_dir)
        self.token_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.token_dir, 0o700)
        except OSError:
            pass
        self.config_path = Path(config_path) if config_path else Path(
            os.environ.get("FINEX_GOOGLE_OAUTH_CONFIG", str(Path.home() / ".config" / "finex" / "google_oauth_client.json"))
        )
        self.vault = vault or EncryptedVault(self.token_dir / ".vault.key")
        self.client = client or GoogleGmailClient()
        self._pending_pkce: dict[str, dict[str, Any]] = {}

    def has_client_config(self) -> bool:
        return self.config_path.exists() and self.config_path.is_file()

    def _load_client_credentials(self) -> tuple[str, str | None]:
        if not self.has_client_config():
            raise OAuthStateError("OAuth client config not configured locally (see docs/OAUTH_SETUP.md)")
        raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        block = raw.get("installed") or raw.get("web") or raw
        cid = block.get("client_id")
        csec = block.get("client_secret")
        if not cid or type(cid) is not str:
            raise OAuthStateError("Invalid OAuth client config: missing client_id")
        return cid, (str(csec) if csec else None)

    def _token_file(self, owner_id: str) -> Path:
        safe = "".join(ch for ch in owner_id if ch.isalnum() or ch in ("_", "-", "@", "."))
        return self.token_dir / f"oauth_{safe}.enc.json"

    def build_authorization_url(self, owner_id: str, redirect_uri: str = "http://127.0.0.1:8765/oauth/callback") -> dict[str, str]:
        client_id, _ = self._load_client_credentials()
        verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        state = secrets.token_urlsafe(24)
        self._pending_pkce[state] = {
            "owner_id": owner_id,
            "verifier": verifier,
            "redirect_uri": redirect_uri,
            "expires_at": time.time() + STATE_TTL_S,
        }
        params = urllib.parse.urlencode({
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": READONLY_SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        })
        return {"auth_url": f"{GOOGLE_AUTH_URL}?{params}", "state": state, "scope": READONLY_SCOPE}

    def complete_authorization(self, state: str, code: str, expected_owner_id: str | None = None) -> dict[str, Any]:
        """Complete OAuth callback via real GoogleGmailClient + users.getProfile + encrypted vault."""
        pending = self._pending_pkce.pop(state, None)
        if pending is None or time.time() > float(pending["expires_at"]):
            raise OAuthStateError("Invalid or expired OAuth state")
        if expected_owner_id is not None and pending["owner_id"] != expected_owner_id:
            raise OAuthStateError("OAuth state owner mismatch")

        client_id, client_secret = self._load_client_credentials()
        tok = self.client.exchange_authorization_code(
            client_id, client_secret, code, pending["verifier"], pending["redirect_uri"]
        )
        granted_scope = str(tok.get("scope", ""))
        if set(granted_scope.split()) != {READONLY_SCOPE}:
            raise OAuthStateError(f"Rejected non-readonly OAuth scope: {granted_scope!r}")

        access_token = str(tok.get("access_token", ""))
        if not access_token:
            raise OAuthStateError("Missing access_token in OAuth response")

        # Verify real Google account identity via users.getProfile(userId='me')
        verified_email = self.client.get_profile(access_token)
        expires_in = int(tok.get("expires_in", 3600))
        record = {
            "email": verified_email,
            "scope": READONLY_SCOPE,
            "access_token": access_token,
            "refresh_token": tok.get("refresh_token"),
            "expires_at": int(time.time()) + expires_in,
            "connected": True,
        }
        tf = self._token_file(verified_email)
        tf.write_text(self.vault.encrypt_json(record, aad=verified_email.encode("utf-8")), encoding="utf-8")
        os.chmod(tf, 0o600)
        return {"connected": True, "email": verified_email, "scope": READONLY_SCOPE}

    def get_valid_access_token(self, account_email: str) -> str:
        tf = self._token_file(account_email)
        if not tf.exists():
            raise OAuthStateError("Account is not connected")
        rec = self.vault.decrypt_json(tf.read_text(encoding="utf-8"), aad=account_email.encode("utf-8"))
        if time.time() < float(rec.get("expires_at", 0)) - 30:
            return str(rec["access_token"])
        refresh_tok = rec.get("refresh_token")
        if not refresh_tok:
            raise OAuthStateError("Access token expired and no refresh_token available")
        client_id, client_secret = self._load_client_credentials()
        new_tok = self.client.refresh_access_token(client_id, client_secret, str(refresh_tok))
        rec["access_token"] = str(new_tok["access_token"])
        rec["expires_at"] = int(time.time()) + int(new_tok.get("expires_in", 3600))
        tf.write_text(self.vault.encrypt_json(rec, aad=account_email.encode("utf-8")), encoding="utf-8")
        os.chmod(tf, 0o600)
        return str(rec["access_token"])

    def get_connection_status(self, account_email: str) -> dict[str, Any]:
        tf = self._token_file(account_email)
        if not tf.exists():
            return {"connected": False, "email": None, "scope": None, "oauth_config_present": self.has_client_config()}
        rec = self.vault.decrypt_json(tf.read_text(encoding="utf-8"), aad=account_email.encode("utf-8"))
        return {
            "connected": bool(rec.get("connected")),
            "email": rec.get("email"),
            "scope": rec.get("scope"),
            "oauth_config_present": self.has_client_config(),
        }

    def revoke_and_disconnect(self, account_email: str) -> dict[str, Any]:
        """Fail-closed local deletion FIRST, then attempt remote revocation at Google."""
        tf = self._token_file(account_email)
        if not tf.exists():
            return {"disconnected": True, "had_connection": False, "remote_revoked": False}
        token_to_revoke = None
        try:
            rec = self.vault.decrypt_json(tf.read_text(encoding="utf-8"), aad=account_email.encode("utf-8"))
            token_to_revoke = rec.get("refresh_token") or rec.get("access_token")
        finally:
            tf.unlink(missing_ok=True)
        remote_ok = self.client.revoke_token(str(token_to_revoke)) if token_to_revoke else False
        return {"disconnected": True, "had_connection": True, "remote_revoked": remote_ok}

    @staticmethod
    def validate_pilot_authorization(auth: PilotAuthorization) -> None:
        if not auth.authorized or not auth.readonly_confirmed:
            raise PilotPolicyError("Se requiere autorización explícita del propietario en modo solo lectura.")
        if auth.max_messages < 1 or auth.max_messages > MAX_PILOT_MESSAGES:
            raise PilotPolicyError(f"El límite piloto debe estar entre 1 y {MAX_PILOT_MESSAGES} correos.")
        if auth.auto_sync is not False:
            raise PilotPolicyError("La sincronización automática está prohibida en el piloto.")
        if auth.raw_gmail_to_llm is not False:
            raise PilotPolicyError("Está prohibido enviar contenido bruto de Gmail al LLM.")
        if not auth.sources or not set(auth.sources).issubset(ALLOWED_PILOT_SOURCES):
            raise PilotPolicyError(f"Fuentes permitidas en piloto: {sorted(ALLOWED_PILOT_SOURCES)}.")
