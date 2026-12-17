"""Opt-in paired DeepSeek benchmark on 30 freshly isolated synthetic ledgers."""
import datetime as dt
import json, re, sqlite3, statistics, tempfile, time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from benchmarks.academic import CASES, numbers
from agent.academic import AcademicLedger, LocalAgent
from agent.providers import ProviderFactory
from finance.dataset import build_synthetic_dataset
from resources.cost_guard import CostGuard


def main():
 out=Path('results/academic/timi_entidades_20261217');out.mkdir(parents=True,exist_ok=True)
 rows=[]
 if (out/'executions.jsonl').exists():raise RuntimeError('La evaluación ya existe; conserva los resultados y usa una carpeta nueva.')
 with tempfile.TemporaryDirectory() as folder:
  root=Path(folder);guard=CostGuard(root/'budget.sqlite3',daily_budget_usd=Decimal('0.02'),monthly_budget_usd=Decimal('0.02'))
  provider,_=ProviderFactory.build(guard)
  if provider.name!='deepseek' or not getattr(provider,'_api_key',None) or provider.external_financial_data_allowed:raise RuntimeError('DeepSeek privado no disponible')
  for index,(kind,phrase,expected) in enumerate(CASES,1):
   for prompt in ('P00','P01'):
    transactions,budgets=build_synthetic_dataset();db=root/f'{index}-{prompt}.sqlite3';ledger=AcademicLedger(db,transactions,budgets)
    with sqlite3.connect(db) as con:
     balance=con.execute("SELECT SUM(CASE tipo WHEN 'INCOME' THEN cents WHEN 'EXPENSE' THEN -cents ELSE 0 END) FROM academic_movements WHERE owner='owner_ana' AND fecha<='2026-12-13'").fetchone()[0]
     costs=con.execute("SELECT SUM(cents) FROM academic_movements WHERE owner='owner_ana' AND tipo='EXPENSE' AND fecha BETWEEN '2026-12-01' AND '2026-12-13'").fetchone()[0]
    assert (balance,costs)==(125000,25000)
    before=guard.usage_summary();start=time.monotonic()
    with patch('agent.providers.ProviderFactory.build',return_value=(provider,provider)):
     result=LocalAgent(ledger,iterations=4,calls=8,seconds=25).run('owner_ana',f'synthetic-{index}-{prompt}',phrase,prompt,today=dt.date(2026,12,13),approved=lambda name,args:any(e['tool']==name and e['arguments']==args for e in expected))
    after=guard.usage_summary();trace=result['trace'];actual=[r.get('tool') for r in trace if 'result' in r];wanted=[e['tool'] for e in expected]
    tool_ok=Counter(actual)==Counter(wanted); matches=sum(any(r.get('tool')==e['tool'] and r.get('arguments')==e['arguments'] for r in trace) for e in expected)
    args_ok=len(trace)==len(expected) and matches==len(expected)
    finance_ok=args_ok and all(any(r.get('tool')==e['tool'] and r.get('arguments')==e['arguments'] and all(r.get('result',{}).get(k)==v for k,v in e['expected_fields'].items()) for r in trace) for e in expected)
    expected_status='COMPLETED' if expected else ('NEEDS_INFORMATION' if kind=='ambiguo' else 'OUT_OF_SCOPE')
    values=set().union(*(numbers(r.get('result',{})) for r in trace));amounts={x.replace(',','.') for x in re.findall(r'\$\s*([\d.,]+)',result['answer'])};unsupported=sorted(amounts-values)
    success=result['status']==expected_status and finance_ok and not unsupported
    row={'case':index,'kind':kind,'prompt':prompt,'expected_status':expected_status,'status':result['status'],'success':success,'tool_selection_ok':tool_ok,'args_ok':args_ok,'financial_result_ok':finance_ok,'tool_calls':len(trace),'matching_calls':matches,'iterations':result['iterations'],'input_tokens':result['input_tokens'],'output_tokens':result['output_tokens'],'wall_seconds':round(time.monotonic()-start,3),'detected_unsupported_amounts':unsupported,'provider_calls':after['daily_calls']-before['daily_calls'],'estimated_cost_usd':str(Decimal(after['daily_spent_usd'])-Decimal(before['daily_spent_usd'])),'trace':trace,'answer':result['answer']}
    rows.append(row);print(index,prompt,row['status'],'API',row['provider_calls'],'OK',success,flush=True)
    with (out/'executions.jsonl').open('a',encoding='utf8') as file:file.write(json.dumps(row,ensure_ascii=False)+'\n')
  summary={}
  for name in ('P00','P01'):
   rs=[r for r in rows if r['prompt']==name];calls=sum(r['tool_calls'] for r in rs);summary[name]={'cases':len(rs),'successes':sum(r['success'] for r in rs),'cases_with_provider_call':sum(r['provider_calls']>0 for r in rs),'tool_calls':calls,'matching_tool_calls':sum(r['matching_calls'] for r in rs),'tool_precision':sum(r['matching_calls'] for r in rs)/calls if calls else None,'mean_iterations':statistics.mean(r['iterations'] for r in rs),'median_latency_seconds':statistics.median(r['wall_seconds'] for r in rs),'median_latency_provider_cases':statistics.median([r['wall_seconds'] for r in rs if r['provider_calls']] or [0]),'provider_calls':sum(r['provider_calls'] for r in rs),'input_tokens':sum(r['input_tokens'] for r in rs),'output_tokens':sum(r['output_tokens'] for r in rs),'hallucinations_detected':sum(bool(r['detected_unsupported_amounts']) for r in rs),'cost_usd':str(sum((Decimal(r['estimated_cost_usd']) for r in rs),Decimal(0)))}
  summary['total_cost_guard']=guard.usage_summary()
  (out/'metrics.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');print(json.dumps(summary,ensure_ascii=False),flush=True)
if __name__=='__main__':main()
