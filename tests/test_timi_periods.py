import datetime as dt
import json
from types import SimpleNamespace
from agent.personal_agent import PersonalAgent

class Provider:
    name = 'simulado'
    model = 'simulado'
    def chat_decision(self, **kwargs):
        return SimpleNamespace(content=json.dumps({'action':'execute','calls':[{'name':'resumen_financiero','arguments':{}}]}),input_miss_tokens=0,input_hit_tokens=0,output_tokens=0)

def test_explicit_calendar_periods_override_model_default(tmp_path):
    agent=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Provider())
    today=dt.date(2026,12,16)
    for text, period in [('¿Cómo voy este mes?',('2026-12-01','2026-12-31')),('¿Cómo voy el mes pasado?',('2026-11-01','2026-11-30')),('¿Cómo voy esta semana?',('2026-12-14','2026-12-20')),('¿Cómo voy hoy?',('2026-12-16','2026-12-16'))]:
        result=agent.run('qa','test',text,today=today)
        assert (result['period']['start'],result['period']['end'])==period

def test_easier_followup_retains_category_and_period(tmp_path):
    class Explainer(Provider):
        def chat_decision(self, **kwargs):
            raise AssertionError('La reformulación no necesita proveedor')
    agent=PersonalAgent(tmp_path/'ledger.sqlite3',provider=Explainer())
    agent.memory.record_turn('qa','chat',{'plan':['gastos_por_rubro'],'period':['2026-11-01','2026-11-30'],'category':'alimentacion'})
    result=agent.run('qa','chat','Explícame más fácil',today=dt.date(2026,12,16))
    assert result['period']=={'start':'2026-11-01','end':'2026-11-30'}
    assert 'alimentación' in result['natural_reply']
    assert 'No tengo compras' in result['natural_reply']
