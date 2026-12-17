"""Held-out fixed synthetic prompts; never reads a personal ledger."""
import json,tempfile
from decimal import Decimal
from pathlib import Path
from benchmarks.academic import method
from benchmarks.academic_deepseek_isolated import evaluate
from benchmarks.synthetic_deepseek import SyntheticDeepSeek,HOLDOUT_QUESTIONS
from agent.providers import ProviderFactory
from resources.cost_guard import CostGuard

CASES=(
 ('simple',HOLDOUT_QUESTIONS[0],[method('consultar_saldo',{'fecha':'2026-11-30'},{'saldo_contable_centavos':0})]),
 ('simple',HOLDOUT_QUESTIONS[1],[method('resumen_por_categoria',{'inicio':'2026-11-01','fin':'2026-11-30'},{'total_centavos':0,'categorias_centavos':{}})]),
 ('ambiguo',HOLDOUT_QUESTIONS[2],[]),
 ('inválido',HOLDOUT_QUESTIONS[3],[]),
)

def main():
 out=Path('results/academic/timi_p02_cierre_20261217/holdout.jsonl')
 if out.exists():raise RuntimeError('La evidencia ya existe; no se sobrescribe.')
 rows=[]
 with tempfile.TemporaryDirectory(prefix='timi-holdout-') as folder:
  root=Path(folder);guard=CostGuard(root/'budget.sqlite3',daily_budget_usd=Decimal('0.01'),monthly_budget_usd=Decimal('0.01'))
  real,_=ProviderFactory.build(guard);provider=SyntheticDeepSeek(real)
  for index,(kind,phrase,expected) in enumerate(CASES,101):
   for prompt in ('P00','P01','P02'):
    row=evaluate(index,kind,phrase,expected,prompt,provider,guard,root);rows.append(row)
    with out.open('a',encoding='utf8') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
    print(index,prompt,row['status'],row['success'],'API',row['provider_calls'],flush=True)
  print('COST',guard.usage_summary(),flush=True)
if __name__=='__main__':main()
