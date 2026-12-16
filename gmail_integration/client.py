"""Real Google OAuth 2.0 + Gmail API REST transport adapter (P1, P2).

Uses a single production adapter with a pluggable `http_transport` so integration tests
exercise the exact same code path with a mock Google HTTP transport (never hitting real
Google servers during automated tests).
"""
from __future__ import annotations

import base64
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GMAIL_PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
GMAIL_MESSAGES_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"

MAX_MIME_DEPTH = 6
MAX_BODY_BYTES = 262144  # 256 KiB


class GmailTransportError(RuntimeError):
    """Raised on HTTP/network/protocol errors with Google APIs."""


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    body: bytes


HttpTransport = Callable[[str, str, dict[str, str], bytes | None, float], HttpResponse]


def default_https_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    data: bytes | None,
    timeout_s: float,
) -> HttpResponse:
    """Real HTTPS transport with no environment proxies and bounded read."""
    if not url.startswith("https://"):
        raise GmailTransportError("Only HTTPS URLs are permitted for Google APIs")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            raw = resp.read(MAX_BODY_BYTES + 1)
            if len(raw) > MAX_BODY_BYTES:
                raise GmailTransportError("Google API response exceeded 256 KiB bound")
            return HttpResponse(resp.status, raw)
    except urllib.error.HTTPError as exc:
        err_body = exc.read(4096) if exc.fp else b""
        return HttpResponse(exc.code, err_body)
    except Exception as exc:
        raise GmailTransportError(f"Network error contacting Google API: {exc}") from exc


def _b64url_decode(data: str) -> str:
    padded = data + "=" * ((4 - len(data) % 4) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    return raw[:MAX_BODY_BYTES].decode("utf-8", errors="replace")


def _strip_html(raw_html: str) -> str:
    no_script = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    with_breaks = re.sub(r"</(?:tr|p|div|li|h[1-6])>|<br\s*/?>", "\n", no_script, flags=re.I)
    with_cells = re.sub(r"</(?:td|th)>", " | ", with_breaks, flags=re.I)
    no_tags = re.sub(r"<[^>]+>", " ", with_cells)
    unescaped = html.unescape(no_tags).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip(" |") for line in unescaped.splitlines()]
    return "\n".join(line for line in lines if line)


def extract_safe_text_from_payload(payload: dict[str, Any], depth: int = 0) -> str:
    """Safely extract text/plain or stripped text/html from nested Gmail MIME payload.

    Ignores attachments during text-only pilot; enforces MAX_MIME_DEPTH and MAX_BODY_BYTES.
    """
    if depth > MAX_MIME_DEPTH or not isinstance(payload, dict):
        return ""
    mime = str(payload.get("mimeType", "")).lower()
    body = payload.get("body") or {}
    if body.get("attachmentId"):
        return ""  # Never download attachments in text-only pilot

    if mime == "text/plain" and body.get("data"):
        return _b64url_decode(str(body["data"]))
    if mime == "text/html" and body.get("data"):
        return _strip_html(_b64url_decode(str(body["data"])))

    parts = payload.get("parts") or []
    plain_chunks: list[str] = []
    html_chunks: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        pmime = str(part.get("mimeType", "")).lower()
        txt = extract_safe_text_from_payload(part, depth + 1)
        if txt:
            if pmime == "text/plain":
                plain_chunks.append(txt)
            else:
                html_chunks.append(txt)
    if plain_chunks:
        return "\n".join(plain_chunks)[:MAX_BODY_BYTES]
    return "\n".join(html_chunks)[:MAX_BODY_BYTES]


class GoogleGmailClient:
    def __init__(self, transport: HttpTransport = default_https_transport, timeout_s: float = 10.0) -> None:
        self.transport = transport
        self.timeout_s = timeout_s

    def exchange_authorization_code(
        self,
        client_id: str,
        client_secret: str | None,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> dict[str, Any]:
        form: dict[str, str] = {
            "client_id": client_id,
            "code": code,
            "code_verifier": code_verifier,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
        if client_secret:
            form["client_secret"] = client_secret
        body = urllib.parse.urlencode(form).encode("utf-8")
        resp = self.transport(
            "POST",
            GOOGLE_TOKEN_URL,
            {"Content-Type": "application/x-www-form-urlencoded"},
            body,
            self.timeout_s,
        )
        if resp.status != 200:
            raise GmailTransportError(f"Token exchange failed (HTTP {resp.status})")
        tok = json.loads(resp.body.decode("utf-8"))
        tok["obtained_at"] = int(time.time())
        return tok

    def refresh_access_token(
        self,
        client_id: str,
        client_secret: str | None,
        refresh_token: str,
    ) -> dict[str, Any]:
        form: dict[str, str] = {
            "client_id": client_id,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
        if client_secret:
            form["client_secret"] = client_secret
        body = urllib.parse.urlencode(form).encode("utf-8")
        resp = self.transport(
            "POST",
            GOOGLE_TOKEN_URL,
            {"Content-Type": "application/x-www-form-urlencoded"},
            body,
            self.timeout_s,
        )
        if resp.status != 200:
            raise GmailTransportError(f"Token refresh failed (HTTP {resp.status})")
        tok = json.loads(resp.body.decode("utf-8"))
        tok["obtained_at"] = int(time.time())
        return tok

    def revoke_token(self, token: str) -> bool:
        body = urllib.parse.urlencode({"token": token}).encode("utf-8")
        try:
            resp = self.transport(
                "POST",
                GOOGLE_REVOKE_URL,
                {"Content-Type": "application/x-www-form-urlencoded"},
                body,
                self.timeout_s,
            )
            return resp.status == 200
        except GmailTransportError:
            return False

    def get_profile(self, access_token: str) -> str:
        resp = self.transport(
            "GET",
            GMAIL_PROFILE_URL,
            {"Authorization": f"Bearer {access_token}"},
            None,
            self.timeout_s,
        )
        if resp.status != 200:
            raise GmailTransportError(f"users.getProfile failed (HTTP {resp.status})")
        data = json.loads(resp.body.decode("utf-8"))
        email = str(data.get("emailAddress", "")).strip().lower()
        if not email or "@" not in email:
            raise GmailTransportError("users.getProfile returned invalid emailAddress")
        return email

    def list_messages(self, access_token: str, query: str, max_results: int = 5) -> list[str]:
        ids, _ = self.list_messages_page(access_token, query, max_results=max(1, min(max_results, 25)))
        return ids

    def list_messages_page(
        self,
        access_token: str,
        query: str,
        max_results: int = 50,
        page_token: str | None = None,
    ) -> tuple[list[str], str | None]:
        params: dict[str, str] = {"q": query, "maxResults": str(max(1, min(max_results, 100)))}
        if page_token:
            params["pageToken"] = page_token
        qs = urllib.parse.urlencode(params)
        last_err: Exception | None = None
        for attempt in range(3):
            resp = self.transport(
                "GET",
                f"{GMAIL_MESSAGES_URL}?{qs}",
                {"Authorization": f"Bearer {access_token}"},
                None,
                self.timeout_s,
            )
            if resp.status == 200:
                data = json.loads(resp.body.decode("utf-8"))
                ids = [str(m["id"]) for m in (data.get("messages") or []) if m.get("id")]
                return ids, data.get("nextPageToken")
            if resp.status in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(0.5 * (attempt + 1))
                last_err = GmailTransportError(f"users.messages.list transient HTTP {resp.status}")
                continue
            raise GmailTransportError(f"users.messages.list failed (HTTP {resp.status})")
        raise last_err or GmailTransportError("users.messages.list failed after retries")

    def get_message(self, access_token: str, message_id: str) -> dict[str, str]:
        url = f"{GMAIL_MESSAGES_URL}/{urllib.parse.quote(message_id, safe='')}?format=full"
        resp = self.transport(
            "GET",
            url,
            {"Authorization": f"Bearer {access_token}"},
            None,
            self.timeout_s,
        )
        if resp.status != 200:
            raise GmailTransportError(f"users.messages.get failed (HTTP {resp.status})")
        data = json.loads(resp.body.decode("utf-8"))
        if str(data.get("id", "")) != message_id:
            raise GmailTransportError("Gmail returned mismatched message ID")
        payload = data.get("payload") or {}
        headers = {str(h.get("name", "")).lower(): str(h.get("value", "")) for h in (payload.get("headers") or [])}
        body_text = extract_safe_text_from_payload(payload)
        return {
            "id": message_id,
            "from": headers.get("from", ""),
            "subject": headers.get("subject", ""),
            "date_header": headers.get("date", ""),
            "body_text": body_text,
        }
