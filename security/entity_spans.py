"""Explicit, bounded entity mentions. Unknown or unquoted identities are not inferred."""
import re

_PATTERN = re.compile(r'\b(cuenta|fuente|comercio|destinatario|beneficiario|remitente|categoria|categoría)\s*"([^"\r\n]{1,120})"', re.I)
_KINDS = {'cuenta':'account','fuente':'source','comercio':'merchant','destinatario':'recipient','beneficiario':'recipient','remitente':'sender','categoria':'category','categoría':'category'}

def mentions(text):
    found = []
    for match in _PATTERN.finditer(text):
        value = match.group(2).strip()
        if not value or any(ord(c)<32 for c in value): raise ValueError('Referencia de entidad inválida')
        found.append((match.start(),match.end(),_KINDS[match.group(1).casefold()],value))
    if len({item[2] for item in found}) != len(found):
        raise ValueError('Más de una entidad para el mismo filtro')
    return found
