"""Gmail OAuth 2.0 (readonly), financial extraction, and idempotent sync for FINEX Personal."""
from .extractor import ExtractedTransaction, extract_from_email
from .oauth import GmailOAuthManager, OAuthStateError, PilotPolicyError, READONLY_SCOPE
from .sync_store import PersonalSyncStore

__all__ = [
    "ExtractedTransaction",
    "GmailOAuthManager",
    "OAuthStateError",
    "PersonalSyncStore",
    "PilotPolicyError",
    "READONLY_SCOPE",
    "extract_from_email",
]
