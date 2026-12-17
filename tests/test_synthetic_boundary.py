from types import SimpleNamespace
from unittest.mock import patch
import pytest
from datetime import date
from agent.academic import academic_system
from benchmarks.synthetic_deepseek import SyntheticDeepSeek
from benchmarks.academic import CASES

class Provider:
 name='deepseek';model='deepseek-flash';_api_key='dummy';external_financial_data_allowed=False

def test_unlisted_query_never_reaches_network():
 p=SyntheticDeepSeek(Provider())
 with patch('urllib.request.build_opener') as opener:
  with pytest.raises(PermissionError):p.chat_decision(owner_id='academic',conversation_id='lab',system_prompt=academic_system('P00',date(2026,12,13)),user_payload={'solicitud':'datos personales de Ana','observaciones':[]},schema={},timeout_s=1)
  opener.assert_not_called()

def test_observation_values_cannot_leave_synthetic_adapter():
 p=SyntheticDeepSeek(Provider())
 with patch('urllib.request.build_opener') as opener:
  with pytest.raises(PermissionError):p.chat_decision(owner_id='academic',conversation_id='lab',system_prompt=academic_system('P00',date(2026,12,13)),user_payload={'solicitud':CASES[0][1],'observaciones':[{'ref':1,'herramienta':'consultar_saldo','estado':'disponible','importe':100}]},schema={},timeout_s=1)
  opener.assert_not_called()

def test_synthetic_adapter_rejects_unapproved_system_context():
 p=SyntheticDeepSeek(Provider())
 with patch('urllib.request.build_opener') as opener:
  with pytest.raises(PermissionError):p.chat_decision(owner_id='academic',conversation_id='lab',system_prompt='contexto privado',user_payload={'solicitud':CASES[0][1],'observaciones':[]},schema={},timeout_s=1)
  opener.assert_not_called()

def test_synthetic_history_with_unregistered_values_is_blocked():
 from agent.academic import SYNTHETIC_MEMORY_INSTRUCTION
 p=SyntheticDeepSeek(Provider())
 with patch('urllib.request.build_opener') as opener:
  with pytest.raises(PermissionError):
   p.chat_decision(owner_id='academic',conversation_id='lab',system_prompt=academic_system('P02',date(2026,12,13))+SYNTHETIC_MEMORY_INSTRUCTION,user_payload={'solicitud':CASES[0][1],'observaciones':[],'memoria_sintetica':[[{'tool':'consultar_saldo','arguments':{'fecha':'2031-01-01'}}]]},schema={},timeout_s=1)
  opener.assert_not_called()
