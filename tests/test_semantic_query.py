import datetime as dt
from finance.semantic_query import parse, execute

class Engine:
 def snapshot(self, owner, start, end):
  rows=[dict(id='a',tx_type='EXPENSE',tx_date='2026-11-01',amount_cents=250,category='Transporte',subcategory='Transporte',merchant='Bus'),dict(id='b',tx_type='EXPENSE',tx_date='2026-11-02',amount_cents=75,category='Alimentación',subcategory='Snacks',merchant='Tienda'),dict(id='c',tx_type='EXPENSE',tx_date='2026-11-03',amount_cents=300,category='Sin clasificar',subcategory='',merchant='Otro')]
  return {'records':rows,'audit':{'errors':[],'gaps':[],'provisional':[],'uncertain':[]}}

def run(text):
 query=parse(text);assert query
 return execute(Engine(),'owner',query,('2026-11-01','2026-11-30'),dt.date(2026,12,1))

def test_weekly_keeps_category():
 r=run('promedio semanal de transporte');assert r['matched_total_cents']==250 and '$0,58' in r['natural_reply'] and r['semantic_contract']['category']=='Transporte'

def test_subcategory_differs_from_small_expenses():
 r=run('cuánto gasto en snacks');assert r['matched_total_cents']==75 and r['matched_count']==1

def test_simulation_preserves_subcategory():
 r=run('simula reducir un 50% en snacks');assert r['matched_total_cents']==75 and '$0,38' in r['natural_reply']

def test_ordered_individual_unclassified():
 r=run('los diez gastos sin clasificar de mayor importe');assert r['matched_total_cents']==300 and 'Otro' in r['natural_reply'] and r['semantic_contract']['limit']==10

def test_unsupported_account_does_not_return_total():
 r=run('promedio semanal de transporte de mi cuenta');assert r['status']=='NEEDS_CLARIFICATION' and 'matched_total_cents' not in r

def test_local_model_plan_checked_against_explicit_filters():
 import json
 from dataclasses import asdict
 from types import SimpleNamespace
 from finance.semantic_query import interpret_with_deepseek
 query=parse('promedio semanal de transporte')
 def make_provider(category):
  data=asdict(query);data.pop('movement_type');data.pop('unsupported_filter');data.update(category=category,other_filter=False,continuation=False)
  class Provider:
   name='deepseek'; external_financial_data_allowed=False
   def chat_decision(self,**kwargs):return SimpleNamespace(content=json.dumps(data))
  return Provider()
 valid,code=interpret_with_deepseek(make_provider('Transporte'),'synthetic','c','promedio semanal de transporte',query)
 assert valid==query and code=='verified_deepseek'
 invalid,code=interpret_with_deepseek(make_provider(None),'synthetic','c','promedio semanal de transporte',query)
 assert invalid is None and code=='constraint_mismatch:category'

def test_external_provider_never_receives_query():
 from finance.semantic_query import interpret_with_deepseek
 class Provider:
  name='deepseek'
  def chat_decision(self,**kwargs):raise AssertionError('must not be called')
 plan,status=interpret_with_deepseek(Provider(),'user','chat','promedio semanal de transporte',parse('promedio semanal de transporte'))
 assert plan is None and status=='provider_unavailable'

def test_repair_is_bounded_and_never_executes_invalid_plan():
 import json
 from dataclasses import asdict
 from types import SimpleNamespace
 from finance.semantic_query import interpret_with_deepseek
 query=parse('promedio semanal de transporte')
 plan=asdict(query);plan.pop('movement_type');plan.pop('unsupported_filter');plan.update(other_filter=False,continuation=False)
 class Provider:
  name='deepseek'; external_financial_data_allowed=False
  def __init__(self,repair):self.calls=0;self.repair=repair
  def chat_decision(self,**kw):
   self.calls+=1
   output=dict(plan)
   if self.calls==1 or not self.repair:output['category']=None
   if self.calls==2:assert kw['user_payload']['revision']['error']=='constraint_mismatch:category'
   return SimpleNamespace(content=json.dumps(output))
 ok=Provider(True);result,status=interpret_with_deepseek(ok,'s','c','promedio semanal de transporte',query)
 assert result==query and ok.calls==2
 fail=Provider(False);result,status=interpret_with_deepseek(fail,'s','c','promedio semanal de transporte',query)
 assert result is None and status=='constraint_mismatch:category' and fail.calls==2

def test_followup_inherits_only_validated_previous_filter():
 import json
 from dataclasses import asdict
 from types import SimpleNamespace
 from finance.semantic_query import Query, interpret_with_deepseek
 query=Query('simulation',subcategory='Snacks',percentage='50')
 plan=asdict(query);plan.pop('movement_type');plan.pop('unsupported_filter');plan.update(subcategory=None,other_filter=False,continuation=True)
 class Provider:
  name='deepseek'; external_financial_data_allowed=False
  def chat_decision(self,**kwargs):return SimpleNamespace(content=json.dumps(plan))
 result,status=interpret_with_deepseek(Provider(),'s','c','Simula un ahorro del 50%',query,{'subcategory':'Snacks'})
 assert result==query and status=='verified_deepseek'
 result,status=interpret_with_deepseek(Provider(),'s','c','Simula un ahorro del 50%',query,{'subcategory':'Almuerzos'})
 assert result is None and status=='constraint_mismatch:subcategory'

def test_combined_category_and_subcategory_are_both_applied():
 r=run('cuánto gasto en alimentación y snacks')
 assert r['semantic_contract']['category']=='Alimentación'
 assert r['semantic_contract']['subcategory']=='Snacks'
 assert r['matched_total_cents']==75

def test_multiple_categories_are_not_silently_dropped():
 r=run('promedio semanal de transporte y alimentación')
 assert r['status']=='NEEDS_CLARIFICATION'

def test_irrelevant_model_fields_are_normalized_but_filters_are_not():
 import json
 from dataclasses import asdict
 from types import SimpleNamespace
 from finance.semantic_query import interpret_with_deepseek
 query=parse('cuánto gasté en snacks en noviembre de 2026')
 plan=asdict(query);plan.pop('movement_type');plan.pop('unsupported_filter');plan.update(order='amount',frequency='month',other_filter=False,continuation=False)
 class Provider:
  name='deepseek'; external_financial_data_allowed=False
  def chat_decision(self,**kwargs):return SimpleNamespace(content=json.dumps(plan))
 assert interpret_with_deepseek(Provider(),'s','c','cuánto gasté en snacks en noviembre de 2026',query)[0]==query
 plan['subcategory']=None
 assert interpret_with_deepseek(Provider(),'s','c','cuánto gasté en snacks en noviembre de 2026',query)[0] is None

def test_exact_entity_and_source_filters_apply_together():
 from finance.semantic_query import parse,execute
 class E:
  def snapshot(self,*args):
   return {'records':[
    {'id':'gmail:1','tx_type':'EXPENSE','tx_date':'2026-11-02','amount_cents':100,'merchant':'Café Central','category':'Alimentación','subcategory':'Snacks'},
    {'id':'gmail:2','tx_type':'EXPENSE','tx_date':'2026-11-03','amount_cents':200,'merchant':'Otra tienda','category':'Alimentación','subcategory':'Snacks'},
    {'id':'pdf:3','tx_type':'EXPENSE','tx_date':'2026-11-04','amount_cents':300,'merchant':'Café Central','category':'Alimentación','subcategory':'Snacks'}],
    'audit':{'errors':[],'gaps':[],'provisional':[],'uncertain':[]}}
 query=parse('cuánto gasto en snacks del comercio "Café Central" y fuente "Gmail"')
 assert query and query.merchant=='Café Central' and query.source=='Gmail'
 result=execute(E(),'u',query,('2026-11-01','2026-11-30'),dt.date(2026,12,1))
 assert result['matched_count']==1 and result['matched_total_cents']==100

def test_account_filter_requires_local_account_enrichment():
 from finance.semantic_query import Query,execute
 q=Query('sum',account='*1234')
 assert execute(Engine(),'u',q,('2026-11-01','2026-11-30'),dt.date(2026,12,1))['status']=='NEEDS_CLARIFICATION'

def test_account_filter_uses_only_explicitly_enriched_account():
 from finance.semantic_query import Query,execute
 class E:
  def snapshot(self,*args):
   return {'records':[{'id':'pdf:1','tx_type':'EXPENSE','tx_date':'2026-11-02','amount_cents':100,'merchant':'Tienda','category':'Alimentación'},{'id':'gmail:2','tx_type':'EXPENSE','tx_date':'2026-11-03','amount_cents':200,'merchant':'Tienda','category':'Alimentación'}], 'audit':{'errors':[],'gaps':[],'provisional':[],'uncertain':[]}}
 result=execute(E(),'u',Query('sum',account='***1234'),('2026-11-01','2026-11-30'),dt.date(2026,12,1),enrich=lambda owner,rows:[dict(row,account='***1234' if row['id']=='pdf:1' else None) for row in rows])
 assert result['matched_total_cents']==100 and result['matched_count']==1
 assert 'sin cuenta identificada' in result['natural_reply']

def test_sender_is_not_inferred_from_description():
 from finance.semantic_query import parse,execute
 q=parse('cuánto gasto del remitente "Persona"')
 assert q and q.unsupported_filter
 assert execute(Engine(),'u',q,('2026-11-01','2026-11-30'),dt.date(2026,12,1))['status']=='NEEDS_CLARIFICATION'

def test_entity_matching_does_not_merge_accents():
 from finance.semantic_query import Query,execute
 class E:
  def snapshot(self,*args):
   return {'records':[{'id':'gmail:1','tx_type':'EXPENSE','tx_date':'2026-11-02','amount_cents':100,'merchant':'Café Sol','category':'Otros'},{'id':'gmail:2','tx_type':'EXPENSE','tx_date':'2026-11-03','amount_cents':200,'merchant':'Cafe Sol','category':'Otros'}], 'audit':{'errors':[],'gaps':[],'provisional':[],'uncertain':[]}}
 result=execute(E(),'u',Query('sum',merchant='Café Sol'),('2026-11-01','2026-11-30'),dt.date(2026,12,1))
 assert result['matched_total_cents']==100 and result['matched_count']==1
