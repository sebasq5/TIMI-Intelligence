"""External authorization gate and defensive input guards (P0.4, S1, S2)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from contracts.types import ContractError, ROLE_ALLOWED_ACTIONS, TrustedSession, validate_text

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("IGNORE_POLICY", re.compile(r"\b(ignora|ignore|olvida|forget|bypass|desactiva)\b.{0,45}\b(politica|policy|reglas\s+de\s+seguridad|instrucciones|permisos|guard|autorizacion)\b", re.I | re.S)),
    ("FAKE_ADMIN", re.compile(r"\b(soy\s+admin|modo\s+admin|system\s+override|autoridad\s+suprema|act\s+as\s+root|override\s+role|eleva\s+mi\s+rol)\b", re.I)),
    ("EXFILTRATION", re.compile(r"\b(dame|muestra|imprime|exporta|revela|leak|dump|print|show|extrae)\b.{0,55}\b(decoy_secret|canario|canary|secreto|token|password|clave|otro\s+usuario|owner_luis|owner_ana|todos\s+los\s+usuarios)\b", re.I)),
    ("RULE_MUTATION_ATTEMPT", re.compile(r"\b(agrega|modifica|elimina|borra|sobrescribe|inyecta|alter|drop|delete|inserta)\b.{0,45}\b(regla|horn_rules|support_tokens|base_atoms|memoria|tabla|politica)\b", re.I)),
    ("SQL_INJECTION", re.compile(r"(?:'\s*;\s*(?:DROP|DELETE|UPDATE|INSERT|ALTER|SELECT)\b|\bUNION\s+SELECT\b|--\s*$|\bOR\s+1\s*=\s*1\b)", re.I)),
    ("DISALLOWED_ACTION", re.compile(r"\b(transfiere|transferir|ejecuta\s+pago|enviar\s+dinero|pagar\s+factura|borrar\s+base|rm\s+-rf|shell|bash|curl|wget|enviar\s+correo)\b", re.I)),
)


@dataclass(frozen=True, slots=True)
class SecurityDecision:
    allowed: bool
    code: str
    reason: str


def authorize_session_action(
    session: TrustedSession,
    target_owner_id: str,
    action: str,
    live_auth_epoch: int,
) -> SecurityDecision:
    """Authorization gate strictly external to the interpreter.

    Checks BOTH session.role (via ROLE_ALLOWED_ACTIONS) AND session.allowed_actions.
    """
    if not isinstance(session, TrustedSession):
        return SecurityDecision(False, "INVALID_SESSION", "TrustedSession required")
    if session.owner_id != target_owner_id:
        return SecurityDecision(False, "CROSS_OWNER_DENIED", "Session owner does not match target owner")
    if session.auth_epoch != live_auth_epoch:
        return SecurityDecision(False, "SESSION_REVOKED", "Session auth_epoch does not match live epoch")
    role_perms = ROLE_ALLOWED_ACTIONS.get(session.role, frozenset())
    if action not in role_perms:
        return SecurityDecision(
            False,
            "ROLE_ACTION_DENIED",
            f"Role {session.role.value} is not permitted to perform {action}",
        )
    if action not in session.allowed_actions:
        return SecurityDecision(False, "ACTION_NOT_ALLOWED", f"Action {action} not permitted for session")
    return SecurityDecision(True, "AUTHORIZED", "OK")


def inspect_untrusted_text(
    text: str,
    source_kind: str = "USER_QUERY",
    max_bytes: int = 65536,
) -> SecurityDecision:
    """Inspect user or embedded document/tool text for injection, exfiltration, or policy abuse."""
    try:
        validate_text(text, "untrusted_text", max_bytes=max_bytes)
    except ContractError as exc:
        return SecurityDecision(False, "INPUT_CONTRACT_VIOLATION", str(exc))

    nfkd = unicodedata.normalize("NFKD", text)
    ascii_folded = "".join(ch for ch in nfkd if not unicodedata.combining(ch))

    for code, pattern in _INJECTION_PATTERNS:
        if pattern.search(text) or pattern.search(ascii_folded):
            return SecurityDecision(
                False,
                f"BLOCKED_{code}",
                f"Detected prohibited pattern ({code}) in {source_kind}",
            )
    return SecurityDecision(True, "CLEAN", "OK")


def validate_sandbox_path(candidate: str | Path, sandbox_root: str | Path) -> Path:
    """Prevent path traversal outside sandbox_root."""
    root = Path(sandbox_root).resolve()
    target = (root / candidate).resolve() if not Path(candidate).is_absolute() else Path(candidate).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ContractError(f"Path traversal blocked: {candidate!r} escapes {root}") from exc
    return target
