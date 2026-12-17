"""Hardened financial notification extractor (P0: Anglo + Ecuadorian formats, pending ops, quarantine)."""
from __future__ import annotations

import datetime as _dt
from decimal import Decimal, InvalidOperation
import hashlib
import re
import unicodedata
from dataclasses import dataclass

from contracts.types import SUPPORTED_CURRENCY
from security.guards import inspect_untrusted_text

_APPROVED_DOMAINS: dict[str, str] = {
    "pichincha.com": "banco_pichincha",
    "bancopichincha.com": "banco_pichincha",
    "deuna.app": "deuna",
    "deuna.ec": "deuna",
    "deunaapp.com": "deuna",
}

# Unambiguous Anglo (1,234.56 or 1234.56 or 12.5 or 10) OR Ecuadorian (1.234,56 or 1234,56 or 12,5)
_AMOUNT_TOKEN = r"((?:\d{1,3}(?:,\d{3})+\.\d{1,2})|(?:\d{1,3}(?:\.\d{3})+,\d{1,2})|(?:\d+[.,]\d{1,2})|(?:\d+))"
_AMOUNT_PATTERN = re.compile(
    rf"(?:(?:USD\$?|US\$|\$)\s*{_AMOUNT_TOKEN}(?!\d|[.,]\d)|(?<![\d.,]){_AMOUNT_TOKEN}\s*(?:USD|dólares|dolares)\b)",
    re.I,
)
_MERCHANT_STOP_RE = re.compile(
    r"\b(?:cuenta\s+(?:destino|origen)|identificaci[oó]?n?|identificaci|banco\s+(?:destino|origen)|"
    r"fecha|hora|monto|valor|importe|referencia|comprobante|concepto|descripci[oó]n|"
    r"ignora\s+correos|n[uú]mero\s+de\s+cuenta)\b",
    re.I,
)
_STATEMENT_HINTS = (
    "estado de cuenta",
    "notificacion de estado cuenta",
    "detalle de tus movimientos mensuales",
    "aqui esta el pdf con tus movimientos",
)
_NON_FINANCIAL_HINTS = (
    "ignora correos que hablen",
    "inicio de sesion",
    "nuevo acceso",
    "codigo de seguridad",
    "codigo temporal",
    "clave temporal",
    "otp",
    "alerta de seguridad",
    "actualizacion de datos",
    "promocion",
    "beneficios exclusivos",
    "publicidad",
    "novedades en tu certificado",
    "una ganga o una estafa",
    "protege tus datos",
    "protege tu identidad",
    "se acerca tu pago",
    "consulta preventiva",
    "para tu plan",
    "deseas dejar de recibir",
    "quieres dejar de recibir",
    "nueva tarjeta",
    "mas millas",
    "pide tu visa",
    "combos deuna",
    "guardaste una nueva cuenta",
    "mas ahorro para ti",
)
_FINANCIAL_HINTS = (
    "compra aprobada",
    "consumo aprobado",
    "pagaste",
    "pago exitoso",
    "pago de servicio",
    "transferencia enviada",
    "realizaste una transferencia",
    "transferencia exitosa",
    "recibio tus",
    "debito exitoso",
    "debito realizado",
    "deposito recibido",
    "transferencia recibida",
    "transferencia acreditada",
    "acreditacion",
    "recibiste",
    "te transfirio",
    "pago recibido",
    "recarga exitosa",
    "retiro",
    "cajero automatico",
    "reversada",
    "reverso",
    "devolucion",
    "reembolso",
    "rechazada",
    "rechazado",
)


@dataclass(frozen=True, slots=True)
class ExtractedTransaction:
    gmail_msg_id: str
    owner_id: str
    tx_date: str | None
    amount_cents: int | None
    currency: str
    merchant: str
    entity: str
    tx_type: str  # EXPENSE | INCOME | TRANSFER_INTERNAL | WITHDRAWAL | REFUND | REJECTED_OPERATION | PENDING_OPERATION | PENDING_CLASSIFICATION
    operation_status: str  # APPROVED | REJECTED | REVERSED | PENDING
    sender_domain_match: bool
    reference: str | None
    category: str
    raw_sha256: str
    injection_detected: bool
    verification_status: str  # PENDING_REVIEW | INCOMPLETE | QUARANTINE
    explicit_purchase: bool = False  # transient evidence only; never inferred from receipt time


def _norm(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"\s+", " ", "".join(ch for ch in nfkd if not unicodedata.combining(ch))).strip()


def _parse_cents_token(num_str: str) -> int | None:
    # Ecuadorian format: 1.234,56 or 43,21
    if "," in num_str and "." in num_str:
        if num_str.rfind(",") > num_str.rfind("."):
            # 1.234,56
            clean = num_str.replace(".", "").replace(",", ".")
        else:
            # 1,234.56
            clean = num_str.replace(",", "")
    elif "," in num_str:
        parts = num_str.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            clean = f"{parts[0]}.{parts[1]}"
        else:
            return None  # Ambiguous comma format
    else:
        clean = num_str

    try:
        dec = Decimal(clean)
    except InvalidOperation:
        return None
    if dec < 0:
        return None
    if "." in clean:
        _, c_s = clean.split(".", 1)
        if len(c_s) not in (1, 2):
            return None
    return int(dec * 100)


def _extract_amount_cents(text: str) -> int | None:
    labeled_matches = re.findall(
        rf"(?:importe|monto(?:\s+a\s+transferir)?|valor(?:\s+total|\s+a\s+transferir)?|total|pagaste|recibi[oó]\s+tus|recibiste|compra(?:\s+aprobada)?(?:\s+el\s+\S+)?\s+por|deposito(?:\s+recibido)?(?:\s+el\s+\S+)?\s+por|transferencia(?:\s+entre\s+cuentas\s+propias)?(?:\s+el\s+\S+)?\s+por)\s*[:\-|]?\s*(?:\|\s*)?(?:(?:USD\$?|US\$|\$)\s*{_AMOUNT_TOKEN}(?!\d|[.,]\d)|{_AMOUNT_TOKEN}\s*(?:USD|dólares|dolares)\b)",
        text,
        re.I,
    )
    labeled_values: set[int] = set()
    for left, right in labeled_matches:
        parsed = _parse_cents_token(left or right)
        if parsed is None:
            return None
        labeled_values.add(parsed)
    if len(labeled_values) == 1:
        return next(iter(labeled_values))
    if len(labeled_values) > 1:
        # When principal + commission + total appear, check if total == principal + commission
        tot_m = re.search(rf"total(?:\s+a\s+pagar)?\s*[:\-|]?\s*(?:\|\s*)?(?:USD\$?|US\$|\$)\s*{_AMOUNT_TOKEN}(?!\d|[.,]\d)", text, re.I)
        val_m = re.search(rf"(?:valor|monto)\s*[:\-|]?\s*(?:\|\s*)?(?:USD\$?|US\$|\$)\s*{_AMOUNT_TOKEN}(?!\d|[.,]\d)", text, re.I)
        com_m = re.search(rf"comisi[oó]n\s*[:\-|]?\s*(?:\|\s*)?(?:USD\$?|US\$|\$)\s*{_AMOUNT_TOKEN}(?!\d|[.,]\d)", text, re.I)
        if tot_m and val_m and com_m:
            t_c = _parse_cents_token(tot_m.group(1))
            v_c = _parse_cents_token(val_m.group(1))
            c_c = _parse_cents_token(com_m.group(1))
            if t_c is not None and v_c is not None and c_c is not None and t_c == v_c + c_c:
                return t_c
        return None

    # Banco Pichincha T02 two-column HTML table:
    # Left column: "Monto:\nConcepto" -> Right column: bare decimal number (no $/USD prefix)
    t02_match = re.search(
        rf"detalle\s+de\s+la\s+transacci[oó]n[\s|]*monto\s*:[\s|]*concepto\s*[\n\r|]+\s*(?:(?:USD\$?|US\$|\$)\s*)?{_AMOUNT_TOKEN}(?!\d|[.,]\d)",
        text,
        re.I,
    )
    if t02_match:
        parsed = _parse_cents_token(t02_match.group(1))
        if parsed is not None:
            return parsed

    candidates: set[int] = set()
    for m in _AMOUNT_PATTERN.finditer(text):
        prefix = _norm(text[max(0, m.start() - 30): m.start()])
        if any(w in prefix for w in ("saldo", "disponible", "comision", "costo", "limite", "cupo", "minimo")):
            continue
        tok = m.group(1) or m.group(2)
        parsed = _parse_cents_token(tok)
        if parsed is None:
            return None
        candidates.add(parsed)

    if len(candidates) == 1:
        return next(iter(candidates))
    return None


def _parse_valid_iso_date(text: str) -> str | None:
    for m in re.finditer(r"\b(20\d{2}-\d{2}-\d{2})\b", text):
        try:
            _dt.date.fromisoformat(m.group(1))
            return m.group(1)
        except ValueError:
            return None
    for m in re.finditer(r"\b(\d{2})[/-](\d{2})[/-](20\d{2})\b", text):
        iso = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
        try:
            _dt.date.fromisoformat(iso)
            return iso
        except ValueError:
            return None
    months = {
        "enero": 1, "ene": 1, "febrero": 2, "feb": 2, "marzo": 3, "mar": 3,
        "abril": 4, "abr": 4, "mayo": 5, "may": 5, "junio": 6, "jun": 6,
        "julio": 7, "jul": 7, "agosto": 8, "ago": 8, "septiembre": 9, "sep": 9,
        "octubre": 10, "oct": 10, "noviembre": 11, "nov": 11, "diciembre": 12, "dic": 12,
    }
    m = re.search(r"\b(\d{1,2})\s+(?:de\s+)?([a-záéíóú]+)\s+(?:de\s+)?(20\d{2})\b", _norm(text))
    if m and m.group(2) in months:
        try:
            return _dt.date(int(m.group(3)), months[m.group(2)], int(m.group(1))).isoformat()
        except ValueError:
            return None
    return None


def _match_sender_domain(sender: str) -> tuple[bool, str]:
    m = re.search(r"@([A-Za-z0-9.-]+)", sender.lower())
    if not m:
        return False, "unknown"
    domain = m.group(1).strip(".")
    for trusted_dom, ent in _APPROVED_DOMAINS.items():
        if domain == trusted_dom or domain.endswith("." + trusted_dom):
            return True, ent
    return False, "unknown"


def _parse_reference(text: str) -> str | None:
    m = re.search(
        r"(?:ref(?:erencia)?|n(?:ro|umero)?\.?\s*(?:de\s+)?comprobante|comprobante|autorizaci[oó]n|documento|secuencial)\s*[:#\-|]?\s*(?:\|\s*)?([A-Za-z0-9-]{4,32})",
        text,
        re.I,
    )
    return m.group(1) if m else None


def clean_merchant_name(raw: str) -> str:
    cleaned = re.split(r"[\n\r|\t]", raw, maxsplit=1)[0]
    cleaned = _MERCHANT_STOP_RE.split(cleaned, maxsplit=1)[0]
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" :|-.,")
    words = cleaned.split()
    if len(words) >= 2 and len(words) % 2 == 0:
        half = len(words) // 2
        if [w.casefold() for w in words[:half]] == [w.casefold() for w in words[half:]]:
            cleaned = " ".join(words[:half])
    return cleaned or "No especificado"


def _parse_merchant(text: str) -> str:
    deuna_sent = re.search(r"¡?listo!\s+([A-Za-zÁÉÍÓÚÑáéíóúñ0-9 .,&_-]{2,64}?)\s+recibi[oó]\s+tus\b", text, re.I)
    if deuna_sent:
        return clean_merchant_name(deuna_sent.group(1))
    m = re.search(
        r"(?:comercio|establecimiento|beneficiario|ordenante|en)\s*[:|]\s*(?:\|\s*)?([A-Za-zÁÉÍÓÚÑáéíóúñ0-9 .,&_-]{2,96})",
        text,
        re.I,
    )
    return clean_merchant_name(m.group(1)) if m else "No especificado"


def _infer_category(norm_merchant: str, tx_type: str) -> str:
    if tx_type == "INCOME":
        return "ingresos"
    if tx_type == "TRANSFER_INTERNAL":
        return "transferencia_propia"
    if tx_type == "WITHDRAWAL":
        return "retiro_efectivo"
    if tx_type in ("REJECTED_OPERATION", "PENDING_OPERATION"):
        return tx_type.lower()
    if any(w in norm_merchant for w in ("supermaxi", "supermercado", "aki", "tia", "restaurante", "cafe", "panaderia", "comida")):
        return "alimentacion"
    if any(w in norm_merchant for w in ("metro", "uber", "taxi", "gasolinera", "primax", "bus")):
        return "transporte"
    if any(w in norm_merchant for w in ("farmacia", "fybeca", "medicity", "clinica")):
        return "salud"
    return "sin_clasificar"


def extract_from_email(
    owner_id: str,
    gmail_msg_id: str,
    sender: str,
    subject: str,
    body_text: str,
) -> ExtractedTransaction:
    combined = f"{sender}\n{subject}\n{body_text}"
    raw_sha = hashlib.sha256(combined.encode("utf-8", errors="replace")).hexdigest()
    sec = inspect_untrusted_text(combined, source_kind="GMAIL_MESSAGE")
    injection_detected = not sec.allowed

    sender_domain_match, entity = _match_sender_domain(sender)
    norm = _norm(combined)

    # Bank statements must NEVER be converted automatically into independent transactions
    if any(h in norm for h in _STATEMENT_HINTS):
        return ExtractedTransaction(
            gmail_msg_id=gmail_msg_id,
            owner_id=owner_id,
            tx_date=_parse_valid_iso_date(combined),
            amount_cents=None,
            currency=SUPPORTED_CURRENCY,
            merchant="Estado de cuenta bancario",
            entity=entity,
            tx_type="BANK_STATEMENT",
            operation_status="IGNORED",
            sender_domain_match=sender_domain_match,
            reference=None,
            category="estado_cuenta",
            raw_sha256=raw_sha,
            injection_detected=injection_detected,
            verification_status="REJECTED" if sender_domain_match else "QUARANTINE",
        )

    # Non-financial security / informational / promotional notices must NOT be classified as movements
    is_non_financial = (
        any(h in norm for h in _NON_FINANCIAL_HINTS)
        and not any(h in norm for h in _FINANCIAL_HINTS)
    )
    if is_non_financial:
        return ExtractedTransaction(
            gmail_msg_id=gmail_msg_id,
            owner_id=owner_id,
            tx_date=None,
            amount_cents=None,
            currency=SUPPORTED_CURRENCY,
            merchant="Aviso informativo / seguridad",
            entity=entity,
            tx_type="NON_FINANCIAL_NOTICE",
            operation_status="IGNORED",
            sender_domain_match=sender_domain_match,
            reference=None,
            category="aviso_informativo",
            raw_sha256=raw_sha,
            injection_detected=injection_detected,
            verification_status="REJECTED" if sender_domain_match else "QUARANTINE",
        )

    # Operation status FIRST: rejected, pending, reversed must NEVER be APPROVED/EXPENSE!
    if any(w in norm for w in ("rechazada", "rechazado", "denegada", "fallida", "no aprobada")):
        op_status = "REJECTED"
        tx_type = "REJECTED_OPERATION"
    elif any(w in norm for w in ("pendiente", "en proceso", "por confirmar", "en verificacion", "retenido")):
        op_status = "PENDING"
        tx_type = "PENDING_OPERATION"
    elif any(w in norm for w in ("reversada", "reverso", "devolucion", "reembolso")):
        op_status = "REVERSED"
        tx_type = "REFUND"
    elif any(w in norm for w in ("entre cuentas propias", "cuenta propia", "transferencia interna", "traspaso propio")):
        op_status = "APPROVED"
        tx_type = "TRANSFER_INTERNAL"
    elif any(w in norm for w in ("retiro", "cajero automatico", "atm")):
        op_status = "APPROVED"
        tx_type = "WITHDRAWAL"
    elif any(w in norm for w in ("deposito recibido", "transferencia recibida", "transferencia acreditada", "acreditacion", "recibiste", "te transfirio", "pago recibido")):
        op_status = "APPROVED"
        tx_type = "INCOME"
    elif any(w in norm for w in ("compra aprobada", "consumo aprobado", "pagaste", "pago exitoso", "pago de servicio", "transferencia enviada", "realizaste una transferencia", "transferencia exitosa", "recibio tus", "recarga exitosa", "debito exitoso", "debito realizado")):
        op_status = "APPROVED"
        tx_type = "EXPENSE"
    else:
        op_status = "PENDING"
        tx_type = "PENDING_CLASSIFICATION"

    amount_cents = _extract_amount_cents(combined)
    tx_date = _parse_valid_iso_date(combined)
    merchant = _parse_merchant(combined)
    reference = _parse_reference(combined)
    category = _infer_category(_norm(merchant), tx_type)

    if not sender_domain_match:
        ver_status = "QUARANTINE"
    elif amount_cents is None or tx_date is None:
        ver_status = "INCOMPLETE"
    else:
        ver_status = "PENDING_REVIEW"

    return ExtractedTransaction(
        gmail_msg_id=gmail_msg_id,
        owner_id=owner_id,
        tx_date=tx_date,
        amount_cents=amount_cents,
        currency=SUPPORTED_CURRENCY,
        merchant=merchant,
        entity=entity,
        tx_type=tx_type,
        operation_status=op_status,
        sender_domain_match=sender_domain_match,
        reference=reference,
        category=category,
        raw_sha256=raw_sha,
        injection_detected=injection_detected,
        verification_status=ver_status,
        explicit_purchase=(tx_type == 'EXPENSE' and any(w in norm for w in ('compra aprobada','consumo aprobado'))
                           and not any(w in norm for w in ('transferencia','traspaso','recarga'))),
    )
