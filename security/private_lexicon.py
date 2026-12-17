"""Per-user lexicon of private entity values, built and kept on this device.

The lexicon is never transmitted. It lets the abstraction layer recognise
private names (merchants, recipients, senders, accounts, sources and private
categories) even when the user writes them without quotes, so they can be
replaced with request-local opaque references before any external call.
"""
from __future__ import annotations

import re
import unicodedata

KINDS = ('merchant', 'recipient', 'sender', 'account', 'source', 'category')
# Public labels of the canonical taxonomy; they are not private categories.
PUBLIC_CATEGORIES = {'transporte', 'alimentacion', 'sin clasificar', 'ingresos', 'snacks', 'almuerzos',
                     'salario', 'salud', 'educacion', 'otros', 'transferencias'}
_MIN_LEN = 3
_MAX_VALUES = 2000


def fold(text: str) -> str:
    text = ''.join(c for c in unicodedata.normalize('NFKD', str(text).casefold()) if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[\W_]+', ' ', text).split())


def _pattern(folded: str) -> str:
    return r'(?<![^\W_])' + r'[\W_]+'.join(re.escape(part) for part in folded.split()) + r'(?![^\W_])'


class PrivateLexicon:
    """Immutable mapping folded value -> (kind, original value), scoped to one owner."""

    def __init__(self, owner: str, entries: dict[str, set[str]] | None = None):
        if not isinstance(owner, str) or not owner:
            raise ValueError('Propietario inválido')
        self.owner = owner
        self._values: dict[str, tuple[str, str]] = {}
        for kind, values in (entries or {}).items():
            if kind not in KINDS:
                raise ValueError('Tipo de entidad no admitido')
            for value in values or ():
                self.add(kind, value)

    def add(self, kind: str, value) -> None:
        if kind not in KINDS or not isinstance(value, str):
            return
        folded = fold(value)
        if len(folded) < _MIN_LEN or len(folded) > 120 or len(self._values) >= _MAX_VALUES:
            return
        if kind == 'category' and folded in PUBLIC_CATEGORIES:
            return
        # The first kind seen wins; explicit nouns in the request may override it.
        self._values.setdefault(folded, (kind, value.strip()))

    def __len__(self) -> int:
        return len(self._values)

    def values(self):
        return [value for _, value in self._values.values()]

    def find(self, normalized_text: str, public_words=frozenset()):
        """Return non-overlapping (start, end, kind, value) spans, longest first.

        Values made only of public vocabulary (e.g. a merchant literally named
        "transporte") identify nobody and would hide the user's intent, so they
        are not substituted; the residual validation still applies to them.
        """
        spans = []
        taken = []
        for folded in sorted(self._values, key=len, reverse=True):
            if all(part in public_words for part in folded.split()):
                continue
            for match in re.finditer(_pattern(folded), normalized_text):
                if any(match.start() < e and s < match.end() for s, e in taken):
                    continue
                kind, value = self._values[folded]
                taken.append((match.start(), match.end()))
                spans.append((match.start(), match.end(), kind, value))
        return sorted(spans)

    def leaks(self, serialized: str) -> list[str]:
        """Private values that still occur verbatim in an outbound serialization."""
        text = fold(serialized)
        return [value for folded, (_, value) in self._values.items() if re.search(_pattern(folded), text)]


def lexicon_from_records(owner: str, records, private_categories=()) -> PrivateLexicon:
    """Build the lexicon from canonical records already loaded for this owner."""
    lexicon = PrivateLexicon(owner)
    for row in records or ():
        merchant = row.get('merchant')
        if merchant:
            lexicon.add('sender' if row.get('tx_type') == 'INCOME' else 'merchant', merchant)
        if row.get('account'):
            lexicon.add('account', str(row['account']))
        category = row.get('category')
        if category and fold(category) not in PUBLIC_CATEGORIES:
            lexicon.add('category', category)
    for category in private_categories or ():
        lexicon.add('category', category)
    return lexicon
