"""Opt-in real-model persistence test, restricted to fixed synthetic phrases."""
import datetime as dt,tempfile
from decimal import Decimal
from pathlib import Path
from agent.academic import AcademicLedger,LocalAgent
from agent.providers import ProviderFactory
from benchmarks.academic import CASES
from benchmarks.synthetic_deepseek import SyntheticDeepSeek
from finance.dataset import build_synthetic_dataset
from resources.cost_guard import CostGuard

with tempfile.TemporaryDirectory(prefix='timi-memory-') as folder:
 root=Path(folder);guard=CostGuard(root/'budget.sqlite3',daily_budget_usd=Decimal('0.01'),monthly_budget_usd=Decimal('0.01'));real,_=ProviderFactory.build(guard);provider=SyntheticDeepSeek(real)
 ledger=AcademicLedger(root/'ledger.sqlite3',*build_synthetic_dataset());day=dt.date(2026,12,13)
 first=LocalAgent(ledger,provider=provider,fixed_today=day,iterations=4,seconds=35).run('owner_ana','conversation',CASES[0][1],prompt='P02')
 assert first['status']=='COMPLETED',first
 restarted=LocalAgent(AcademicLedger(root/'ledger.sqlite3',*build_synthetic_dataset()),provider=provider,fixed_today=day,iterations=4,seconds=35)
 second=restarted.run('owner_ana','conversation','Consulta otra vez el mismo saldo.',prompt='P02')
 assert second['status']=='COMPLETED' and second['trace'][0]['arguments']=={'fecha':'2026-12-13'},second
 assert second['trace'][0]['result']['saldo_contable_centavos']==125000
 assert not restarted.ledger.memory('owner_luis','conversation')
 print('PASS memoria sintética persistente, seguimiento tras reinstanciar y aislamiento de usuario')
 print('COST',guard.usage_summary())
