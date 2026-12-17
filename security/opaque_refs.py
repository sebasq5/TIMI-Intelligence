"""Request-local opaque references; values never leave the current process."""
from __future__ import annotations
import secrets
import time
import re
from dataclasses import dataclass

_TOKEN = re.compile(r'\bREF_[A-F0-9]{24}\b')

@dataclass(frozen=True)
class _Entry:
    kind: str
    value: str

class OpaqueReferences:
    def __init__(self, owner: str, request: str, *, ttl: float = 120.0):
        if not isinstance(owner,str) or not owner or not isinstance(request,str) or not request or ttl <= 0:
            raise ValueError('Ámbito de referencias inválido')
        self._owner, self._request = owner, request
        self._expires = time.monotonic()+ttl
        self._entries: dict[str,_Entry] = {}

    def _check(self, owner, request):
        if owner != self._owner or request != self._request or time.monotonic() >= self._expires:
            raise PermissionError('Referencia caducada o de otro ámbito')

    def issue(self, owner: str, request: str, kind: str, value: str) -> str:
        self._check(owner,request)
        if kind not in {'account','source','merchant','recipient','sender','amount','date','month','percentage','category'} or not isinstance(value,str) or not value or len(value)>300:
            raise ValueError('Valor o tipo no admitido')
        token='REF_'+secrets.token_hex(12).upper()
        self._entries[token]=_Entry(kind,value)
        return token

    def resolve(self, owner: str, request: str, token: str, kind: str | None = None) -> str:
        self._check(owner,request)
        entry=self._entries.get(token)
        if entry is None or (kind is not None and entry.kind != kind):
            raise PermissionError('Referencia desconocida o tipo incorrecto')
        return entry.value

    def metadata(self, owner: str, request: str) -> list[dict[str,str]]:
        self._check(owner,request)
        return [{'ref':token,'tipo':entry.kind} for token,entry in self._entries.items()]

    def restore(self, owner: str, request: str, value):
        self._check(owner,request)
        if isinstance(value,str):
            # Only complete tokens may occur, and all of them must be issued here.
            def replace(match): return self.resolve(owner,request,match.group(0))
            out=_TOKEN.sub(replace,value)
            if re.search(r'REF_[A-Za-z0-9_]+',out,re.I):
                raise PermissionError('Referencia inventada o alterada')
            return out
        if isinstance(value,list):return [self.restore(owner,request,x) for x in value]
        if isinstance(value,dict):return {k:self.restore(owner,request,v) for k,v in value.items()}
        return value
