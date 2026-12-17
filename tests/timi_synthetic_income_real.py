"""Opt-in synthetic income write with a strict expected approval and SQL oracle."""
import datetime as dt,sqlite3,tempfile
from decimal import Decimal
from pathlib import Path
from agent.academic import AcademicLedger,LocalAgent
from agent.providers import ProviderFactory
from benchmarks.synthetic_deepseek import SyntheticDeepSeek
from finance.dataset import build_synthetic_dataset
from resources.cost_guard import CostGuard

with tempfile.TemporaryDirectory(prefix='timi-income-') as folder:
 root=Path(folder);guard=CostGuard(root/'budget.sqlite3',daily_budget_usd=Decimal('0.01'),monthly_budget_usd=Decimal('0.01'));real,_=ProviderFactory.build(guard);provider=SyntheticDeepSeek(real)
 ledger=AcademicLedger(root/'ledger.sqlite3',*build_synthetic_dataset());expected={'fecha':'2026-12-13','tipo':'INCOME','categoria':'salario','centavos':2500}
 result=LocalAgent(ledger,provider=provider,fixed_today=dt.date(2026,12,13),iterations=4,seconds=35).run('owner_ana','income','Registra un ingreso de USD 25,00 en salario el 2026-12-13.',prompt='P02',approved=lambda name,args:name=='registrar_movimiento' and args==expected)
 with sqlite3.connect(ledger.path) as db:
  income=db.execute("SELECT COUNT(*) FROM academic_movements WHERE owner='owner_ana' AND tipo='INCOME' AND fecha='2026-12-13' AND cents=2500 AND category='salario'").fetchone()[0]
  balance=db.execute("SELECT SUM(CASE tipo WHEN 'INCOME' THEN cents WHEN 'EXPENSE' THEN -cents ELSE 0 END) FROM academic_movements WHERE owner='owner_ana' AND fecha<='2026-12-13'").fetchone()[0]
 assert result['status']=='COMPLETED' and income==1 and balance==127500,(result,income,balance)
 print('PASS P02 ingreso sintético único y saldo SQL:',income,balance,'iteraciones',result['iterations'])
 print('COST',guard.usage_summary())
