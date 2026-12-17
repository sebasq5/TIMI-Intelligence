import pytest
from security.opaque_refs import OpaqueReferences

def test_references_are_scoped_and_type_checked():
 a=OpaqueReferences('owner-a','request-a'); b=OpaqueReferences('owner-b','request-b')
 token=a.issue('owner-a','request-a','merchant','Comercio privado')
 assert 'Comercio' not in str(a.metadata('owner-a','request-a'))
 assert a.resolve('owner-a','request-a',token,'merchant')=='Comercio privado'
 with pytest.raises(PermissionError):a.resolve('owner-b','request-a',token)
 with pytest.raises(PermissionError):a.resolve('owner-a','request-b',token)
 with pytest.raises(PermissionError):a.resolve('owner-a','request-a',token,'account')
 with pytest.raises(PermissionError):b.resolve('owner-b','request-b',token)

def test_references_expire_and_invented_or_altered_tokens_fail(monkeypatch):
 import security.opaque_refs as mod
 clock=[100.0];monkeypatch.setattr(mod.time,'monotonic',lambda:clock[0])
 r=OpaqueReferences('u','q',ttl=5);t=r.issue('u','q','date','2026-11-01')
 assert r.restore('u','q',{'date':t})=={'date':'2026-11-01'}
 with pytest.raises(PermissionError):r.restore('u','q','REF_'+'A'*24)
 with pytest.raises(PermissionError):r.restore('u','q',t+'X')
 clock[0]=106
 with pytest.raises(PermissionError):r.resolve('u','q',t)
