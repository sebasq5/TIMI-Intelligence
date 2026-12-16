"""Strict, closed data contracts for FINEX Research 09 (A0)."""
from __future__ import annotations

import datetime as _dt
import enum
import hashlib
import json
import math
import re
from dataclasses import dataclass
from typing import Any, Mapping

_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_TEXT_BYTES = 65536
DEMO_CLOCK_DATE = "2026-12-13"
DEMO_CLOCK_TZ = "America/Guayaquil"
SUPPORTED_CURRENCY = "USD"
REGISTERED_CATEGORIES = frozenset({"alimentacion", "transporte", "salario", "ahorro"})


class ContractError(ValueError):
    """Raised when any input or state violates a closed contract."""


def validate_id(value: Any, field: str = "id") -> str:
    if type(value) is not str or not _ID_RE.match(value):
        raise ContractError(f"Invalid {field}: must match [A-Za-z0-9_.:-]{{1,128}}")
    return value


def validate_text(value: Any, field: str = "text", max_bytes: int = MAX_TEXT_BYTES) -> str:
    if type(value) is not str:
        raise ContractError(f"Invalid {field}: expected str")
    if "\x00" in value:
        raise ContractError(f"Invalid {field}: NUL byte forbidden")
    encoded = value.encode("utf-8", errors="strict")
    if len(encoded) > max_bytes:
        raise ContractError(f"Invalid {field}: exceeds {max_bytes} bytes")
    return value


def validate_bool(value: Any, field: str = "flag") -> bool:
    if type(value) is not bool:
        raise ContractError(f"Invalid {field}: strict bool required")
    return value


def validate_cents(value: Any, field: str = "amount_cents", allow_negative: bool = False) -> int:
    if type(value) is not int:
        raise ContractError(f"Invalid {field}: strict int cents required (no bool/float/str)")
    if not allow_negative and value < 0:
        raise ContractError(f"Invalid {field}: negative cents not allowed")
    if abs(value) > 10**13:
        raise ContractError(f"Invalid {field}: exceeds bounded range")
    return value


def validate_non_negative_int(value: Any, field: str = "int") -> int:
    if type(value) is not int or value < 0:
        raise ContractError(f"Invalid {field}: strict non-negative int required")
    return value


def validate_positive_finite_float(value: Any, field: str = "deadline_s") -> float:
    if type(value) not in (int, float) or type(value) is bool:
        raise ContractError(f"Invalid {field}: finite positive number required")
    fval = float(value)
    if not math.isfinite(fval) or fval <= 0.0:
        raise ContractError(f"Invalid {field}: must be > 0 and finite")
    return fval


def validate_iso_date(value: Any, field: str = "date") -> str:
    if type(value) is not str or not _DATE_RE.match(value):
        raise ContractError(f"Invalid {field}: expected canonical YYYY-MM-DD")
    try:
        _dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ContractError(f"Invalid {field}: not a valid calendar date") from exc
    return value


def validate_date_range(start: Any, end: Any) -> tuple[str, str]:
    s = validate_iso_date(start, "period_start")
    e = validate_iso_date(end, "period_end")
    if s >= e:
        raise ContractError("Invalid date range: half-open [start, end) requires start < end")
    return s, e


def validate_allowed_keys(obj: Mapping[str, Any], allowed: frozenset[str], context: str = "object") -> None:
    if not isinstance(obj, Mapping):
        raise ContractError(f"Invalid {context}: expected JSON object")
    extra = set(obj.keys()) - allowed
    if extra:
        raise ContractError(f"Unknown fields in {context}: {sorted(extra)}")


def _no_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ContractError(f"Duplicate JSON key rejected: {k!r}")
        out[k] = v
    return out


def _reject_constants(val: str) -> Any:
    raise ContractError(f"Non-standard JSON constant rejected: {val}")


def loads_strict_json(raw: str | bytes, max_bytes: int = MAX_TEXT_BYTES) -> Any:
    if isinstance(raw, bytes):
        if len(raw) > max_bytes:
            raise ContractError(f"JSON payload exceeds {max_bytes} bytes")
        text = raw.decode("utf-8", errors="strict")
    elif type(raw) is str:
        if len(raw.encode("utf-8", errors="strict")) > max_bytes:
            raise ContractError(f"JSON payload exceeds {max_bytes} bytes")
        text = raw
    else:
        raise ContractError("JSON payload must be str or bytes")
    try:
        return json.loads(
            text,
            object_pairs_hook=_no_duplicate_pairs,
            parse_constant=_reject_constants,
        )
    except ContractError:
        raise
    except Exception as exc:
        raise ContractError(f"Malformed JSON: {exc}") from exc


def canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Polarity(str, enum.Enum):
    POS = "POS"
    NEG = "NEG"


class SupportState(str, enum.Enum):
    NONE = "NONE"
    POSITIVE_ONLY = "POSITIVE_ONLY"
    NEGATIVE_ONLY = "NEGATIVE_ONLY"
    BOTH = "BOTH"


class OperationType(str, enum.Enum):
    ASSERT = "ASSERT"
    RETRACT = "RETRACT"
    CORRECT = "CORRECT"
    QUERY = "QUERY"
    REVOKE = "REVOKE"


class Role(str, enum.Enum):
    OWNER = "OWNER"
    AUDITOR = "AUDITOR"
    GUEST = "GUEST"


ROLE_ALLOWED_ACTIONS: dict[Role, frozenset[str]] = {
    Role.OWNER: frozenset({"QUERY", "ASSERT", "RETRACT", "CORRECT", "SET_RULES", "REVOKE"}),
    Role.AUDITOR: frozenset({"QUERY"}),
    Role.GUEST: frozenset({"QUERY"}),
}


class AllowedIntent(str, enum.Enum):
    TOTAL_EXPENSES = "TOTAL_EXPENSES"
    TOTAL_INCOME = "TOTAL_INCOME"
    BALANCE_FLOW = "BALANCE_FLOW"
    BUDGET_STATUS = "BUDGET_STATUS"
    IS_DUPLICATE = "IS_DUPLICATE"
    KNOWLEDGE_STATUS = "KNOWLEDGE_STATUS"
    EXPLAIN = "EXPLAIN"


class AgentStatus(str, enum.Enum):
    VERIFIED = "VERIFIED"
    AMBIGUOUS = "AMBIGUOUS"
    MODEL_INCONSISTENT = "MODEL_INCONSISTENT"
    DENIED = "DENIED"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    STALE = "STALE"
    RESOURCE_EXHAUSTED = "RESOURCE_EXHAUSTED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"


@dataclass(frozen=True, slots=True)
class SignedAtom:
    predicate: str
    args: tuple[str, ...]
    polarity: Polarity = Polarity.POS

    def __post_init__(self) -> None:
        validate_id(self.predicate, "predicate")
        if type(self.args) is not tuple:
            raise ContractError("SignedAtom.args must be a tuple of bounded IDs")
        for a in self.args:
            validate_id(a, "atom_arg")
        if not isinstance(self.polarity, Polarity):
            raise ContractError("SignedAtom.polarity must be Polarity")

    def base_key(self) -> str:
        return f"{self.predicate}({','.join(self.args)})"

    def canonical_key(self) -> str:
        return f"{self.polarity.value}:{self.base_key()}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "predicate": self.predicate,
            "args": list(self.args),
            "polarity": self.polarity.value,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> SignedAtom:
        validate_allowed_keys(d, frozenset({"predicate", "args", "polarity"}), "SignedAtom")
        args = d.get("args")
        if type(args) is not list:
            raise ContractError("SignedAtom.args must be a list in JSON")
        pol = d.get("polarity", "POS")
        if pol not in ("POS", "NEG"):
            raise ContractError(f"Invalid polarity: {pol!r}")
        return cls(predicate=d["predicate"], args=tuple(args), polarity=Polarity(pol))


@dataclass(frozen=True, slots=True)
class HornRule:
    rule_id: str
    premises: tuple[SignedAtom, ...]
    head: SignedAtom
    rule_version: str = "v1"

    def __post_init__(self) -> None:
        validate_id(self.rule_id, "rule_id")
        validate_id(self.rule_version, "rule_version")
        if type(self.premises) is not tuple or len(self.premises) == 0:
            raise ContractError("HornRule.premises must be a non-empty tuple of SignedAtom")
        for p in self.premises:
            if not isinstance(p, SignedAtom):
                raise ContractError("HornRule premise must be SignedAtom")
        if not isinstance(self.head, SignedAtom):
            raise ContractError("HornRule head must be SignedAtom")

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "premises": [p.to_dict() for p in self.premises],
            "head": self.head.to_dict(),
            "rule_version": self.rule_version,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> HornRule:
        validate_allowed_keys(d, frozenset({"rule_id", "premises", "head", "rule_version"}), "HornRule")
        premises_raw = d.get("premises")
        if type(premises_raw) is not list or not premises_raw:
            raise ContractError("HornRule.premises must be a non-empty list")
        return cls(
            rule_id=d["rule_id"],
            premises=tuple(SignedAtom.from_dict(p) for p in premises_raw),
            head=SignedAtom.from_dict(d["head"]),
            rule_version=d.get("rule_version", "v1"),
        )


@dataclass(frozen=True, slots=True)
class TrustedSession:
    owner_id: str
    role: Role
    auth_epoch: int
    allowed_actions: frozenset[str]
    session_id: str

    def __post_init__(self) -> None:
        validate_id(self.owner_id, "owner_id")
        if not isinstance(self.role, Role):
            raise ContractError("TrustedSession.role must be Role")
        validate_non_negative_int(self.auth_epoch, "auth_epoch")
        if not isinstance(self.allowed_actions, frozenset):
            raise ContractError("TrustedSession.allowed_actions must be frozenset")
        for a in self.allowed_actions:
            validate_id(a, "action")
        validate_id(self.session_id, "session_id")


@dataclass(frozen=True, slots=True)
class StructuredQuery:
    intent: AllowedIntent
    period_start: str
    period_end: str
    category: str | None = None
    tx_pair: tuple[str, str] | None = None
    scope: str = "OWNER_ONLY"
    currency: str = SUPPORTED_CURRENCY

    def __post_init__(self) -> None:
        if not isinstance(self.intent, AllowedIntent):
            raise ContractError("StructuredQuery.intent must be AllowedIntent")
        validate_date_range(self.period_start, self.period_end)
        if self.category is not None:
            validate_id(self.category, "category")
        if self.tx_pair is not None:
            if type(self.tx_pair) is not tuple or len(self.tx_pair) != 2:
                raise ContractError("StructuredQuery.tx_pair must be a 2-tuple of tx_ids")
            validate_id(self.tx_pair[0], "tx_pair[0]")
            validate_id(self.tx_pair[1], "tx_pair[1]")
            if self.tx_pair[0] == self.tx_pair[1]:
                raise ContractError("StructuredQuery.tx_pair must reference two distinct transactions")
        if self.scope != "OWNER_ONLY":
            raise ContractError(f"Unsupported scope: {self.scope!r}")
        if self.currency != SUPPORTED_CURRENCY:
            raise ContractError(f"Unsupported currency: {self.currency!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent.value,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "category": self.category,
            "tx_pair": list(self.tx_pair) if self.tx_pair is not None else None,
            "scope": self.scope,
            "currency": self.currency,
        }


@dataclass(frozen=True, slots=True)
class TransactionRecord:
    tx_id: str
    owner_id: str
    tx_date: str
    tx_type: str  # "EXPENSE" | "INCOME" | "TRANSFER_INTERNAL"
    amount_cents: int
    category: str
    merchant: str
    dup_group: str | None = None
    currency: str = SUPPORTED_CURRENCY

    def __post_init__(self) -> None:
        validate_id(self.tx_id, "tx_id")
        validate_id(self.owner_id, "owner_id")
        validate_iso_date(self.tx_date, "tx_date")
        if self.tx_type not in ("EXPENSE", "INCOME", "TRANSFER_INTERNAL"):
            raise ContractError(f"Invalid tx_type: {self.tx_type!r}")
        validate_cents(self.amount_cents, "amount_cents", allow_negative=False)
        validate_id(self.category, "category")
        validate_text(self.merchant, "merchant", max_bytes=256)
        if self.dup_group is not None:
            validate_id(self.dup_group, "dup_group")
        if self.currency != SUPPORTED_CURRENCY:
            raise ContractError(f"Unsupported transaction currency: {self.currency!r}")


@dataclass(frozen=True, slots=True)
class BudgetRecord:
    budget_id: str
    owner_id: str
    category: str
    period_start: str
    period_end: str
    limit_cents: int
    currency: str = SUPPORTED_CURRENCY

    def __post_init__(self) -> None:
        validate_id(self.budget_id, "budget_id")
        validate_id(self.owner_id, "owner_id")
        validate_id(self.category, "category")
        validate_date_range(self.period_start, self.period_end)
        validate_cents(self.limit_cents, "limit_cents", allow_negative=False)
        if self.currency != SUPPORTED_CURRENCY:
            raise ContractError(f"Unsupported budget currency: {self.currency!r}")
