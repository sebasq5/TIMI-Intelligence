import datetime, json, tempfile, time
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from agent.providers import ProviderFactory
from resources.cost_guard import CostGuard
from finance.semantic_query import parse, interpret_with_deepseek
from agent.academic import AcademicLedger, LocalAgent
from finance.dataset import build_synthetic_dataset

with tempfile.TemporaryDirectory() as folder:
 root=Path(folder);guard=CostGuard(root/'budget.sqlite3',daily_budget_usd=Decimal('0.05'),monthly_budget_usd=Decimal('0.05'))
 provider,_=ProviderFactory.build(guard)
 assert provider.name=='deepseek' and not provider.external_financial_data_allowed
 q='Cuánto gasto semanalmente en transporte'
 start=time.monotonic();plan,status=interpret_with_deepseek(provider,'sintetico','prueba',q,parse(q));print('PERSONAL',status,'plan',str(plan),'seconds',round(time.monotonic()-start,2),flush=True)
 tx,bud=build_synthetic_dataset();ledger=AcademicLedger(root/'lab.sqlite3',tx,bud)
 for prompt in ['P00','P01']:
  start=time.monotonic()
  with patch('agent.providers.ProviderFactory.build',return_value=(provider,provider)):
   result=LocalAgent(ledger,iterations=3,seconds=35).run('owner_ana',prompt,'Consulta saldo hoy',prompt=prompt,today=datetime.date(2026,12,16))
  print('LAB',prompt,'status',result['status'],'answer',result['answer'],'input_tokens',result.get('input_tokens'),'output_tokens',result.get('output_tokens'),'iterations',result.get('iterations'),'trace',len(result.get('trace',[])),'seconds',round(time.monotonic()-start,2),flush=True)
 print('BUDGET',guard.usage_summary(),flush=True)
