"""DeepSeek adapter used only by the closed, synthetic academic benchmark.

Accepts literal, pre-registered synthetic test prompts and metadata-only
observations. It is never installed in the web app or personal agent.
"""
import json
import hashlib
import urllib.request
from pathlib import Path
from agent.providers import ProviderResponse
from contracts.types import loads_strict_json
from security.egress_guard import inspect_and_sanitize_egress

HOLDOUT_QUESTIONS = (
    'Consulta mi saldo contable al 2026-11-30.',
    'Resume mis gastos por categoría del 2026-11-01 al 2026-11-30.',
    'Quiero definir un presupuesto pero aún no conozco la cantidad.',
    'No registres ningún movimiento.',
    'Consulta otra vez el mismo saldo.',
    'Registra un ingreso de USD 25,00 en salario el 2026-12-13.',
)
PROMPT_HASHES = {
    'P00':'db68c18ecfa04a244957b473fc75f3677cc75d605588804b2359a351872fed0e',
    'P01':'12c3d5397c83ea5a34d912c39b09f67a33426eaafbc5b50a540b12a4a3af58cf',
    'P02':'1eed58cea1f188b32f38514fef06a513dabe3fb0d5f08e50a0966fd07e29ae84',
}

class SyntheticDeepSeek:
    name='deepseek'
    external_financial_data_allowed=False
    synthetic_context_allowed=True
    def __init__(self, provider):
        if provider.name!='deepseek' or not getattr(provider,'_api_key',None) or provider.external_financial_data_allowed:
            raise ValueError('Se requiere DeepSeek con guardia de privacidad')
        self._provider=provider
        self.model=provider.model
        root=Path(__file__).resolve().parents[1]/'docs'/'academic'
        if any(hashlib.sha256((root/(name+'.txt')).read_bytes()).hexdigest()!=digest for name,digest in PROMPT_HASHES.items()):
            raise PermissionError('Los prompts académicos registrados fueron modificados')
        from benchmarks.academic import CASES
        self._allowed=frozenset(case[1] for case in CASES) | frozenset(HOLDOUT_QUESTIONS)
        self._allowed_history={json.dumps([entry['tool'],entry['arguments']],sort_keys=True) for _,_,expected in CASES for entry in expected}
        self._allowed_history.update({json.dumps(['consultar_saldo',{'fecha':'2026-11-30'}],sort_keys=True), json.dumps(['resumen_por_categoria',{'inicio':'2026-11-01','fin':'2026-11-30'}],sort_keys=True)})

    def chat_decision(self, *, owner_id, conversation_id, system_prompt, user_payload, schema, timeout_s):
        from datetime import date
        from agent.academic import academic_system, SYNTHETIC_MEMORY_INSTRUCTION, REPEATED_CALL_INSTRUCTION
        if owner_id!='academic' or conversation_id!='lab' or type(user_payload) is not dict or not {'solicitud','observaciones'} <= set(user_payload) or not set(user_payload) <= {'solicitud','observaciones','memoria_sintetica'}:
            raise PermissionError('Solo se admite el circuito académico sintético aislado')
        bases={academic_system(p, date(2026,12,13)) for p in ('P00','P01','P02')}
        expected_systems={s+SYNTHETIC_MEMORY_INSTRUCTION for s in bases} if 'memoria_sintetica' in user_payload else bases
        expected_systems |= {s+REPEATED_CALL_INSTRUCTION for s in tuple(expected_systems)}
        if system_prompt not in expected_systems:
            raise PermissionError('El contexto no es un prompt sintético aprobado')
        if user_payload['solicitud'] not in self._allowed:
            raise PermissionError('La consulta no pertenece a los casos sintéticos registrados')
        obs=user_payload['observaciones']
        allowed={'registrar_movimiento','consultar_saldo','resumen_por_categoria','definir_presupuesto','consultar_presupuesto','alerta_de_exceso'}
        if type(obs) is not list or len(obs)>12:
            raise PermissionError('Observaciones sintéticas inválidas')
        for idx,item in enumerate(obs,1):
            if type(item) is not dict or set(item)!={'ref','herramienta','estado'} or item['ref']!=idx or item['herramienta'] not in allowed or item['estado'] not in ('disponible','error'):
                raise PermissionError('Observaciones sintéticas inválidas')
        if 'memoria_sintetica' in user_payload:
            memory=user_payload['memoria_sintetica']
            if type(memory) is not list or len(memory)>3:
                raise PermissionError('Memoria sintética inválida')
            for turn in memory:
                if type(turn) is not list or len(turn)>12:
                    raise PermissionError('Memoria sintética inválida')
                for item in turn:
                    if type(item) is not dict or set(item)!={'tool','arguments'} or json.dumps([item['tool'],item['arguments']],sort_keys=True) not in self._allowed_history:
                        raise PermissionError('La memoria no coincide con los casos sintéticos autorizados')
        decision=inspect_and_sanitize_egress({'system':system_prompt,'payload':user_payload},external_financial_data_allowed=False)
        if not decision.allowed:raise PermissionError(decision.reason)
        self._provider.cost_guard.check_and_reserve()
        data={'model':self.model,'messages':[{'role':'system','content':decision.sanitized_payload['system']},{'role':'user','content':json.dumps(decision.sanitized_payload['payload'],ensure_ascii=False,separators=(',',':'))}], 'temperature':0,'max_tokens':350,'thinking':{'type':'disabled'},'response_format':{'type':'json_object'}}
        req=urllib.request.Request(self._provider.base_url+'/chat/completions',data=json.dumps(data).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+self._provider._api_key})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=timeout_s) as response:
            raw=loads_strict_json(response.read(131073),max_bytes=131072)
        usage=raw.get('usage') or {};hit=int(usage.get('prompt_cache_hit_tokens',0) or 0);total=int(usage.get('prompt_tokens',0) or 0);miss=max(0,total-hit);out=int(usage.get('completion_tokens',0) or 0)
        self._provider.cost_guard.record_usage('academic-synthetic','paired',self.name,self.model,miss,hit,out)
        content=str(((raw.get('choices') or [{}])[0].get('message') or {}).get('content') or '')
        return ProviderResponse(self.name,self.model,content,(),miss,hit,out)
