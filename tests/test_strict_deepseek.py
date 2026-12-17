import json
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from agent.providers import DeepSeekProvider, ProviderFactory, UnavailableDeepSeekProvider
from security.strict_egress import abstract_personal_payload

@pytest.mark.parametrize('text', ['cuanto gaste en Carlos', 'cuanto gaste 23', 'correo ana@example.com', 'cuenta 12345678'])
def test_sensitive_queries_do_not_leave_the_process(text):
 provider=DeepSeekProvider(api_key='test-key')
 with patch('urllib.request.build_opener') as opener:
  with pytest.raises(PermissionError): provider.chat_decision(owner_id='person',conversation_id='private',system_prompt='test',user_payload={'solicitud':text},schema={},timeout_s=1)
  opener.assert_not_called()

def test_only_known_abstract_words_survive():
 assert abstract_personal_payload({'solicitud':'¿Cuánto gasto en transporte este mes?'})=={'solicitud':'cuanto gasto en transporte este mes'}
 assert abstract_personal_payload({'solicitud':'cuanto gasto en transporte 2026-11-01'})=={'solicitud':'cuanto gasto en transporte fecha referenciamarcadora'}
 with pytest.raises(PermissionError):abstract_personal_payload({'solicitud':'hola','anterior':{'percentage':'50'}})

def test_missing_key_never_selects_local_provider(tmp_path, monkeypatch):
 monkeypatch.delenv('DEEPSEEK_API_KEY',raising=False)
 primary,fallback=ProviderFactory.build(env_file=tmp_path/'missing')
 assert isinstance(primary,UnavailableDeepSeekProvider) and fallback is primary
 with pytest.raises(RuntimeError):primary.chat_decision()

def test_provider_forces_egress_disabled():
 assert not DeepSeekProvider(api_key='synthetic-key',external_financial_data_allowed=True).external_financial_data_allowed

def test_percent_and_date_are_replaced_and_only_locally_restored():
 import io
 provider=DeepSeekProvider(api_key='synthetic-key')
 captured=[]
 class Opener:
  def open(self,req,timeout):
   captured.append(req.data.decode())
   body=json.loads(req.data);sent=json.loads(body['messages'][1]['content']);ref=sent['referencias'][0]['ref']
   response={'choices':[{'message':{'content':json.dumps({'percentage':ref})}}],'usage':{}}
   return io.BytesIO(json.dumps(response).encode())
 with patch('urllib.request.build_opener',return_value=Opener()):
  result=provider.chat_decision(owner_id='owner',conversation_id='c',system_prompt='hoy 2023-02-01',user_payload={'solicitud':'Simula un ahorro del 63% en snacks en noviembre de 2024'},schema={},timeout_s=1)
 import re
 without_random_refs=re.sub(r'REF_[A-F0-9]{24}', '[REF]', captured[0])
 assert '63' not in without_random_refs and '2024' not in without_random_refs and '2023-02-01' not in without_random_refs
 assert 'REF_' in captured[0] and json.loads(result.content)['percentage']=='63'

def test_local_entrypoints_are_disabled():
 from agent.providers import OllamaProvider
 from agent.llm_translator import propose_with_local_ollama
 with pytest.raises(RuntimeError):
  OllamaProvider().chat_decision(owner_id='s',conversation_id='c',system_prompt='',user_payload={},schema={},timeout_s=1)
 with pytest.raises(RuntimeError):propose_with_local_ollama('consulta saldo')

def test_generic_identity_fields_are_blocked_even_if_name_is_a_common_word():
 with pytest.raises(PermissionError):abstract_personal_payload({'solicitud':'gasto en comercio transporte'})

def test_opaque_date_is_restored_only_in_authorized_field():
 import io
 response_body=[]
 class Opener:
  def __init__(self, field):self.field=field
  def open(self,req,timeout):
   sent=json.loads(json.loads(req.data)['messages'][1]['content']);ref=sent['referencias'][0]['ref'];response_body.append(json.dumps(sent))
   content={'calls':[{'arguments':{self.field:ref}}]}
   return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(content)}}],'usage':{}}).encode())
 provider=DeepSeekProvider(api_key='synthetic-key')
 args=dict(owner_id='u',conversation_id='c',system_prompt='test',user_payload={'solicitud':'consulta saldo 2026-11-17'},schema={},timeout_s=1)
 with patch('urllib.request.build_opener',return_value=Opener('fecha')):
  assert json.loads(provider.chat_decision(**args).content)['calls'][0]['arguments']['fecha']=='2026-11-17'
 assert '2026-11-17' not in response_body[0]
 with patch('urllib.request.build_opener',return_value=Opener('category')):
  with pytest.raises(PermissionError):provider.chat_decision(**args)

def test_opaque_amount_is_restored_in_typed_field_only():
 import io
 seen=[]
 class Opener:
  def open(self,req,timeout):
   sent=json.loads(json.loads(req.data)['messages'][1]['content']);seen.append(json.dumps(sent));ref=sent['referencias'][0]['ref']
   content={'amount_cents':ref}
   return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(content)}}],'usage':{}}).encode())
 provider=DeepSeekProvider(api_key='synthetic-key')
 with patch('urllib.request.build_opener',return_value=Opener()):
  response=provider.chat_decision(owner_id='u',conversation_id='c',system_prompt='test',user_payload={'solicitud':'simula reducir $73.25 en snacks'},schema={},timeout_s=1)
 assert '73.25' not in seen[0] and json.loads(response.content)['amount_cents']==7325

def test_two_dates_cannot_be_reversed_or_reused():
 import io
 class Opener:
  def __init__(self, mode):self.mode=mode
  def open(self,req,timeout):
   payload=json.loads(json.loads(req.data)['messages'][1]['content']);refs=[x['ref'] for x in payload['referencias']]
   left,right=(refs[1],refs[0]) if self.mode=='reverse' else (refs[0],refs[0])
   content={'calls':[{'arguments':{'inicio':left,'fin':right}}]}
   return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(content)}}],'usage':{}}).encode())
 provider=DeepSeekProvider(api_key='synthetic-key');kwargs=dict(owner_id='u',conversation_id='c',system_prompt='test',user_payload={'solicitud':'resumen de 2026-11-01 al 2026-11-30'},schema={},timeout_s=1)
 for mode in ('reverse','reuse'):
  with patch('urllib.request.build_opener',return_value=Opener(mode)):
   with pytest.raises(PermissionError):provider.chat_decision(**kwargs)

def test_model_cannot_invent_a_reference_even_when_none_was_issued():
 import io
 class Opener:
  def open(self, req, timeout):
   body={'choices':[{'message':{'content':json.dumps({'category':'REF_'+'A'*24})}}],'usage':{}}
   return io.BytesIO(json.dumps(body).encode())
 provider=DeepSeekProvider(api_key='synthetic-key')
 with patch('urllib.request.build_opener',return_value=Opener()):
  with pytest.raises(PermissionError):provider.chat_decision(owner_id='u',conversation_id='q',system_prompt='test',user_payload={'solicitud':'consulta saldo'},schema={},timeout_s=1)

def test_quoted_entities_are_opaque_and_type_checked():
 import io
 captured=[]
 class Opener:
  def __init__(self,wrong=False):self.wrong=wrong
  def open(self,req,timeout):
   body=json.loads(req.data);sent=json.loads(body['messages'][1]['content']);captured.append(sent)
   refs={item['tipo']:item['ref'] for item in sent['referencias']}
   content={'merchant':refs['source'] if self.wrong else refs['merchant'],'source':refs['source']}
   return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(content)}}],'usage':{}}).encode())
 provider=DeepSeekProvider(api_key='synthetic-key');kwargs=dict(owner_id='u',conversation_id='c',system_prompt='test',user_payload={'solicitud':'gasto comercio "Café Secreto" fuente "Gmail"'},schema={},timeout_s=1)
 with patch('urllib.request.build_opener',return_value=Opener()):
  result=json.loads(provider.chat_decision(**kwargs).content)
 assert result=={'merchant':'cafe secreto','source':'gmail'}
 assert 'secreto' not in json.dumps(captured[0]).lower() and 'gmail' not in json.dumps(captured[0]).lower()
 with patch('urllib.request.build_opener',return_value=Opener(True)):
  with pytest.raises(PermissionError):provider.chat_decision(**kwargs)

def test_secret_hidden_in_quoted_entity_is_still_blocked():
 provider=DeepSeekProvider(api_key='synthetic-key')
 with patch('urllib.request.build_opener') as opener:
  with pytest.raises(PermissionError):provider.chat_decision(owner_id='u',conversation_id='c',system_prompt='test',user_payload={'solicitud':'gasto comercio "sk-1234567890abcdef123456"'},schema={},timeout_s=1)
  opener.assert_not_called()

def test_previous_entity_is_reissued_as_opaque_and_not_exposed():
 import io
 from dataclasses import asdict
 from finance.semantic_query import Query
 previous=asdict(Query('sum',merchant='Comercio Reservado'))
 seen=[]
 class Opener:
  def open(self,req,timeout):
   sent=json.loads(json.loads(req.data)['messages'][1]['content']);seen.append(sent)
   token=sent['anterior']['merchant_ref']
   return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps({'merchant':token})}}],'usage':{}}).encode())
 provider=DeepSeekProvider(api_key='synthetic-key')
 with patch('urllib.request.build_opener',return_value=Opener()):
  response=provider.chat_decision(owner_id='u',conversation_id='c',system_prompt='test',user_payload={'solicitud':'simula un ahorro','anterior':previous},schema={},timeout_s=1)
 assert 'reservado' not in json.dumps(seen[0]).lower()
 assert json.loads(response.content)['merchant']=='Comercio Reservado'

def test_private_category_reference_may_use_equivalent_category_field():
 import io
 class Opener:
  def open(self,req,timeout):
   sent=json.loads(json.loads(req.data)['messages'][1]['content']);ref=sent['referencias'][0]['ref']
   content={'category':ref,'private_category':None}
   return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(content)}}],'usage':{}}).encode())
 p=DeepSeekProvider(api_key='synthetic-key')
 with patch('urllib.request.build_opener',return_value=Opener()):
  result=json.loads(p.chat_decision(owner_id='u',conversation_id='c',system_prompt='test',user_payload={'solicitud':'gasto categoria "Reserva Privada"'},schema={},timeout_s=1).content)
 assert result=={'category':None,'private_category':'reserva privada'}
