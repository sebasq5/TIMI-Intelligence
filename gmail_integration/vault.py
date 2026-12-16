"""Authenticated AES-256-GCM encryption at rest for OAuth tokens and personal data (P1)."""
from __future__ import annotations

import base64
import json
import os
import secrets
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class VaultError(RuntimeError):
    """Raised when vault key or ciphertext integrity fails."""


class EncryptedVault:
    """AES-256-GCM vault storing its 32-byte key outside the repository (0600)."""

    def __init__(self, key_path: str | Path | None = None) -> None:
        self.key_path = Path(key_path) if key_path else Path(
            os.environ.get("FINEX_VAULT_KEY_PATH", str(Path.home() / ".config" / "finex" / "vault.key"))
        )
        self._key = self._load_or_create_key()

    def _load_or_create_key(self) -> bytes:
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.key_path.parent, 0o700)
        except OSError:
            pass
        if self.key_path.exists():
            raw = base64.b64decode(self.key_path.read_text(encoding="ascii").strip())
            if len(raw) != 32:
                raise VaultError("Invalid vault key length (expected 32 bytes)")
            return raw
        key = secrets.token_bytes(32)
        self.key_path.write_text(base64.b64encode(key).decode("ascii"), encoding="ascii")
        os.chmod(self.key_path, 0o600)
        return key

    def encrypt_json(self, obj: dict[str, Any], aad: bytes = b"finex-vault-v1") -> str:
        aesgcm = AESGCM(self._key)
        nonce = secrets.token_bytes(12)
        pt = json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ct = aesgcm.encrypt(nonce, pt, aad)
        return json.dumps({
            "v": 1,
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ct": base64.b64encode(ct).decode("ascii"),
        }, sort_keys=True)

    def decrypt_json(self, blob: str, aad: bytes = b"finex-vault-v1") -> dict[str, Any]:
        try:
            env = json.loads(blob)
            nonce = base64.b64decode(env["nonce"])
            ct = base64.b64decode(env["ct"])
            aesgcm = AESGCM(self._key)
            pt = aesgcm.decrypt(nonce, ct, aad)
            return json.loads(pt.decode("utf-8"))
        except Exception as exc:
            raise VaultError(f"Vault decryption/integrity failed: {exc}") from exc
