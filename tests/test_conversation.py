import datetime as dt
import json
import threading
import urllib.request
from types import SimpleNamespace
from agent.conversation import prepare
from agent.personal_agent import PersonalAgent
from web.app import create_server
from gmail_integration.extractor import extract_from_email

TODAY=dt.date(2026,12,16)

class Planner:
    name='simulado';model='simulado'
    def chat_decision(self,**kwargs):
        question=kwargs['user_payload']['solicitud']
        tool='gastos_por_rubro' if 'gasto más' in question else 'patrones_habitos'
        return SimpleNamespace(content=json.dumps({'action':'execute','calls':[{'name':tool,'arguments':{}}]}),input_miss_tokens=0,input_hit_tokens=0,output_tokens=0)


def test_pending_state_survives_restart_and_isolates_conversations(tmp_path):
    a=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Planner())
    first=prepare(a.memory,'ana','one','¿Cuánto gasto en comida?',TODAY)
    assert 'período' in first['reply'] and 'Este mes' in first['options']
    b=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Planner())
    assert 'reply' not in prepare(b.memory,'ana','other','este mes',TODAY)
    assert 'reply' not in prepare(b.memory,'luis','one','este mes',TODAY)
    resolved=prepare(b.memory,'ana','one','este mes',TODAY)
    assert resolved['period']==('2026-12-01','2026-12-31') and 'alimentacion' in resolved['text']
    from agent.conversation import complete
    complete(b.memory,'ana','one')
    assert 'reply' not in prepare(b.memory,'ana','one','este mes',TODAY)


def test_saving_options_custom_and_topic_switch(tmp_path):
    a=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Planner());m=a.memory
    assert 'Ambos' in prepare(m,'ana','one','¿Cómo puedo ahorrar?',TODAY)['options']
    assert 'gastos diarios y suscripciones' in prepare(m,'ana','one','ambos',TODAY)['text']
    from agent.conversation import complete
    complete(m,'ana','one')
    assert 'options' not in prepare(m,'ana','one','¿Cuánto gasté en comida este mes?',TODAY)
    assert 'reply' in prepare(m,'ana','one','¿En qué gasto más?',TODAY)
    assert 'fechas' in prepare(m,'ana','one','Período personalizado',TODAY)['reply']
    assert prepare(m,'ana','one','2026-11-01 a 2026-11-30',TODAY)['period']==('2026-11-01','2026-11-30')
    complete(m,'ana','one')
    prepare(m,'ana','one','¿Cuánto gasto en comida?',TODAY)
    changed=prepare(m,'ana','one','¿Cuánto gasto en transporte esta semana?',TODAY)
    assert changed['text'].endswith('esta semana?') and changed['category']=='transporte' and changed['period']==('2026-12-14','2026-12-20')


def test_api_clarifies_before_financial_execution(tmp_path):
    server,state=create_server(tmp_path/'demo.sqlite3',port=0);state.personal_agent.provider=Planner();threading.Thread(target=server.serve_forever,daemon=True).start()
    owner='test@example.com';cookie=state.issue_personal_cookie_session(owner);base=f'http://127.0.0.1:{server.server_port}'
    item=extract_from_email(owner,'m1','notificaciones@pichincha.com','Compra aprobada','Compra aprobada el 2026-12-13 por USD 43.21 en Comercio: Libreria.')
    state.sync_store.ingest_extracted([item]);state.sync_store.review_transaction(owner,1,'CONFIRMED')
    state.sync_store.set_category(owner,1,'alimentacion')
    def chat(message):
        req=urllib.request.Request(base+'/api/personal/chat',json.dumps({'message':message,'conversation':'chat','ref_date_iso':'2026-12-16'}).encode(),{'Content-Type':'application/json','Cookie':'finex_personal_sid='+cookie})
        with urllib.request.urlopen(req,timeout=10) as r:return json.load(r)
    try:
        original=state.sync_store.answer_personal_query
        calls=[]
        def spy(*args,**kwargs):calls.append(1);return original(*args,**kwargs)
        state.sync_store.answer_personal_query=spy
        result=chat('¿Cuánto gasto en comida?')
        assert result['status']=='NEEDS_CLARIFICATION' and result['options'] and calls==[]
        final=chat('este mes')
        assert final['exact_amount_cents']==4321 and len(calls)==1
        assert final['period_start']=='2026-12-01' and final['period_end']=='2026-12-17'
        assert final['requested_period'] == {'start':'2026-12-01', 'end':'2026-12-31'}
        assert final['effective_period'] == {'start':'2026-12-01', 'end':'2026-12-16'}
        payee=chat('¿Cuánto pagué a Libreria?')
        assert payee['status']=='NEEDS_CLARIFICATION' and 'Este mes' in payee['options']
        exact=chat('Este mes')
        assert exact['exact_amount_cents']==4321 and 'descripción exacta' in exact['natural_reply']
        previous=chat('el anterior')
        assert previous['status']=='NO_DATA' and previous['period']=={'start':'2026-11-01','end':'2026-11-30'}
        unknown=chat('¿Cuánto le pagué?')
        assert unknown['status']=='NEEDS_CLARIFICATION' and 'persona' in unknown['natural_reply']
        direct=chat('Libreria este mes')
        assert direct['exact_amount_cents']==4321
    finally:server.shutdown();server.server_close()


def test_model_can_identify_missing_period_and_persist_it(tmp_path):
    class Clarifying(Planner):
        def chat_decision(self,**kwargs):
            return SimpleNamespace(content=json.dumps({'action':'clarify','calls':[],'missing':['periodo']}),input_miss_tokens=0,input_hit_tokens=0,output_tokens=0)
    a=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Clarifying())
    result=a.run('ana','one','Quiero revisar mis consumos',today=TODAY)
    assert result['status']=='NEEDS_CLARIFICATION' and 'Este mes' in result['options']
    b=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Planner())
    resolved=prepare(b.memory,'ana','one','este mes',TODAY)
    assert resolved['text']=='Quiero revisar mis consumos' and resolved['period']==('2026-12-01','2026-12-31')


def test_ranking_adds_group_tool_when_model_only_selects_total(tmp_path):
    class TotalOnly(Planner):
        def chat_decision(self,**kwargs):
            return SimpleNamespace(content=json.dumps({'action':'execute','calls':[{'name':'resumen_financiero','arguments':{}}]}),input_miss_tokens=0,input_hit_tokens=0,output_tokens=0)
    a=PersonalAgent(tmp_path/'ledger.sqlite3',provider=TotalOnly())
    result=a.run('ana','one','¿En qué gasto más?',today=TODAY,period_override=('2026-12-01','2026-12-31'))
    assert 'gastos_por_rubro' in [x['tool'] for x in result['trace']]
    assert result['period']=={'start':'2026-12-01','end':'2026-12-31'}


def test_followup_period_and_context_barrier(tmp_path):
    from agent.conversation import _last_context
    a=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Planner());m=a.memory
    m.record_turn('ana','one',{'plan':['resumen_financiero'],'period':['2026-10-01','2026-10-31']})
    follow=prepare(m,'ana','one','¿Y cuánto gasté en comida?',TODAY)
    assert follow['period']==('2026-10-01','2026-10-31')
    payee=prepare(m,'ana','one','¿Y cuánto pagué a Libreria?',TODAY)
    assert payee['recipient']=='libreria' and payee['period']==('2026-10-01','2026-10-31')
    prepare(m,'ana','one','¿Cuánto gasto en comida?',TODAY)
    prepare(m,'ana','one','¿Qué sabes de mí?',TODAY)
    assert _last_context(m,'ana','one') is None


def test_ambiguous_topic_change_uses_abstract_planner_without_ledger(tmp_path):
    class Classifier(Planner):
        def chat_decision(self,**kwargs):
            assert set(kwargs['user_payload'])=={'solicitud','contexto'}
            assert 'Libreria' not in kwargs['system_prompt']
            return SimpleNamespace(content='{"relation":"new_topic"}',input_miss_tokens=1,input_hit_tokens=0,output_tokens=1)
    a=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Classifier());m=a.memory
    prepare(m,'ana','one','¿Cuánto gasto en comida?',TODAY)
    result=prepare(m,'ana','one','¿Podrías contarme algo sobre tu funcionamiento?',TODAY,
                   classify_change=lambda text, missing:a.is_new_topic('ana','one',text,missing))
    assert result['text']=='¿Podrías contarme algo sobre tu funcionamiento?'


def test_confirmed_period_survives_failure_and_retry(tmp_path):
    a=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Planner());m=a.memory
    prepare(m,'ana','one','¿En qué gasto más?',TODAY)
    first=prepare(m,'ana','one','esta semana',TODAY)
    assert first['period']==('2026-12-14','2026-12-20')
    b=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Planner())
    retry=prepare(b.memory,'ana','one','Continuar',TODAY)
    assert retry['text']==first['text'] and retry['period']==first['period']


def test_confirmed_period_is_not_asked_again_if_planner_misses_it(tmp_path):
    class Forgetful(Planner):
        def chat_decision(self,**kwargs):
            assert 'ya confirmó el período' in kwargs['system_prompt']
            return SimpleNamespace(content=json.dumps({'action':'clarify','calls':[],'missing':['periodo']}),input_miss_tokens=0,input_hit_tokens=0,output_tokens=0)
    a=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Forgetful())
    result=a.run('ana','chat','¿En qué gasto más?',today=TODAY,period_override=('2026-12-01','2026-12-31'))
    assert result['status'] != 'NEEDS_CLARIFICATION'
    assert result['period']=={'start':'2026-12-01','end':'2026-12-31'}
    assert [t['tool'] for t in result['trace']]==['gastos_por_rubro']


def test_planner_second_question_keeps_confirmed_period(tmp_path):
    from agent.conversation import begin_from_plan
    a=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Planner());m=a.memory
    result=begin_from_plan(m,'ana','one','Revisa mis gastos',['categoria'],('2026-11-01','2026-11-30'))
    assert 'Alimentación' in result['options']
    follow=prepare(m,'ana','one','Alimentación',TODAY)
    assert follow['category']=='alimentacion' and follow['period']==('2026-11-01','2026-11-30')


def test_short_filters_do_not_reuse_context_after_topic_change(tmp_path):
    a=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Planner());m=a.memory
    m.record_turn('ana','chat',{'plan':['resumen_financiero'],'period':['2026-11-01','2026-11-30']})
    selected=prepare(m,'ana','chat','solo comida',TODAY)
    assert selected['period']==('2026-11-01','2026-11-30') and selected['category']=='alimentacion'
    m.record_turn('ana','chat',{'context_reset':True})
    previous=prepare(m,'ana','chat','el anterior',TODAY)
    assert 'consulta' in previous['reply']
    chosen=prepare(m,'ana','chat','solo comida',TODAY)
    assert 'período' in chosen['reply']

def test_semantic_previous_period_with_opening_question_mark(tmp_path):
    agent=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Planner())
    agent.memory.record_turn('ana','one',{'plan':['canonical_filtered_query'],'period':['2026-11-01','2026-11-30'],'semantic_contract':{'operation':'list','category':'Sin clasificar'}})
    result=prepare(agent.memory,'ana','one','¿Y el anterior?',TODAY)
    assert result['period']==('2026-10-01','2026-10-31')
