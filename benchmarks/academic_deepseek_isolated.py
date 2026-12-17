"""Run P00/P01/P02 on official fixed synthetic fixtures, with isolated ledgers."""
import datetime as dt
import json, os, re, sqlite3, statistics, tempfile, time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from benchmarks.academic import CASES, numbers
from benchmarks.synthetic_deepseek import SyntheticDeepSeek, HOLDOUT_QUESTIONS
from agent.academic import AcademicLedger, LocalAgent
from agent.providers import ProviderFactory
from finance.dataset import build_synthetic_dataset
from resources.cost_guard import CostGuard

OUT=Path(os.environ.get('TIMI_EVAL_OUTPUT','results/academic/timi_p02_cierre_20261217'))

def sql_check(path, trace):
    with sqlite3.connect(path) as db:
        for row in trace:
            if 'result' not in row: return False
            name,a,r=row['tool'],row['arguments'],row['result']
            if name=='consultar_saldo':
                val=db.execute("SELECT COALESCE(SUM(CASE tipo WHEN 'INCOME' THEN cents WHEN 'EXPENSE' THEN -cents ELSE 0 END),0) FROM academic_movements WHERE owner=? AND fecha<=?",('owner_ana',a['fecha'])).fetchone()[0]
                if val!=r['saldo_contable_centavos']: return False
            elif name=='resumen_por_categoria':
                vals=dict(db.execute("SELECT category,SUM(cents) FROM academic_movements WHERE owner=? AND tipo='EXPENSE' AND fecha BETWEEN ? AND ? GROUP BY category",('owner_ana',a['inicio'],a['fin'])).fetchall())
                if vals!=r['categorias_centavos'] or sum(vals.values())!=r['total_centavos']:return False
            elif name in ('consultar_presupuesto','alerta_de_exceso'):
                limit=db.execute('SELECT cents FROM academic_budgets WHERE owner=? AND month=? AND category=?',('owner_ana',a['mes'],a['categoria'])).fetchone()
                used=db.execute("SELECT COALESCE(SUM(cents),0) FROM academic_movements WHERE owner=? AND tipo='EXPENSE' AND fecha LIKE ? AND category=?",('owner_ana',a['mes']+'-%',a['categoria'])).fetchone()[0]
                if name=='consultar_presupuesto' and (r['limite_centavos']!=(limit[0] if limit else None) or r['gastado_centavos']!=used):return False
                if name=='alerta_de_exceso' and limit and (r['exceso_centavos']!=max(0,used-limit[0])):return False
            elif name in ('registrar_movimiento','definir_presupuesto'):
                if not r.get('guardado'):return False
                if name=='registrar_movimiento':
                    found=db.execute('SELECT COUNT(*) FROM academic_movements WHERE owner=? AND fecha=? AND tipo=? AND cents=? AND category=?',('owner_ana',a['fecha'],a['tipo'],a['centavos'],a['categoria'])).fetchone()[0]
                else:
                    found=db.execute('SELECT COUNT(*) FROM academic_budgets WHERE owner=? AND month=? AND category=? AND cents=?',('owner_ana',a['mes'],a['categoria'],a['centavos'])).fetchone()[0]
                if found<1:return False
    return True

def evaluate(index,kind,phrase,expected,prompt,provider,guard,root):
    transactions,budgets=build_synthetic_dataset();path=root/f'{index}-{prompt}.sqlite3';ledger=AcademicLedger(path,transactions,budgets)
    with sqlite3.connect(path) as db:
        balance=db.execute("SELECT SUM(CASE tipo WHEN 'INCOME' THEN cents WHEN 'EXPENSE' THEN -cents ELSE 0 END) FROM academic_movements WHERE owner='owner_ana' AND fecha<='2026-12-13'").fetchone()[0]
        expenses=db.execute("SELECT SUM(cents) FROM academic_movements WHERE owner='owner_ana' AND tipo='EXPENSE' AND fecha BETWEEN '2026-12-01' AND '2026-12-13'").fetchone()[0]
    assert (balance,expenses)==(125000,25000)
    before=guard.usage_summary();start=time.monotonic()
    with patch('agent.providers.ProviderFactory.build',return_value=(provider,provider)):
        result=LocalAgent(ledger,iterations=4,calls=8,seconds=35).run('owner_ana',f'{index}-{prompt}',phrase,prompt,today=dt.date(2026,12,13),approved=lambda name,args:any(e['tool']==name and e['arguments']==args for e in expected))
    after=guard.usage_summary();trace=result['trace'];used=[r.get('tool') for r in trace if 'result' in r];wanted=[e['tool'] for e in expected]
    selected=Counter(used)==Counter(wanted)
    matches=sum(any(r.get('tool')==e['tool'] and r.get('arguments')==e['arguments'] for r in trace) for e in expected)
    args_ok=(len(trace)==len(expected) and matches==len(expected)) if expected else len(used)==0
    evidence_ok=len(trace)==len(expected) and all(any(r.get('tool')==e['tool'] and r.get('arguments')==e['arguments'] and all(r.get('result',{}).get(k)==v for k,v in e['expected_fields'].items()) for r in trace) for e in expected)
    if index in (7,8):evidence_ok &= [r.get('tool') for r in trace]==[e['tool'] for e in expected]
    reply=result['answer'];text=reply.casefold()
    no_tool_ok=bool(reply) and (('?' in text or any(w in text for w in ('indica','especifica','necesito','falta'))) if kind=='ambiguo' else any(w in text for w in ('no puedo','no realiz','solo','no tengo','fuera','financ','no estoy')))
    monetary=set(re.findall(r'(?:\$\s*|USD\s*)([\d.,]+)|([\d.,]+)\s*(?:USD|dólares|centavos)',reply,re.I))
    observed=set().union(*(numbers(r.get('result',{})) for r in trace));literal={t for a,b in monetary if (t:=(a or b).rstrip('.,').replace(',','.'))};unsupported=sorted(literal-observed)
    expected_status='COMPLETED' if expected else ('NEEDS_INFORMATION' if kind=='ambiguo' else 'OUT_OF_SCOPE')
    coherent=bool(reply) and not result['withheld_numeric_reply'] and not unsupported and 'no pude completar' not in text and 'no quedó demostrada' not in text
    independent=sql_check(path,trace)
    success=result['status']==expected_status and evidence_ok and coherent and independent and (True if expected else no_tool_ok)
    return {'case':index,'kind':kind,'prompt':prompt,'input':phrase,'expected':expected,**result,'matching_calls':matches,'unsupported_currency_literals':unsupported,'sql_independent_ok':independent,'eval_breakdown':{'tool_selection_ok':selected,'arguments_ok':args_ok,'financial_result_ok':evidence_ok,'request_fulfilled_ok':result['status']==expected_status and (True if expected else no_tool_ok),'response_coherence_ok':coherent},'success':success,'provider_calls':after['daily_calls']-before['daily_calls'],'estimated_cost_usd':str(Decimal(after['daily_spent_usd'])-Decimal(before['daily_spent_usd'])),'elapsed_seconds':round(time.monotonic()-start,3)}

def main():
    OUT.mkdir(parents=True,exist_ok=True);path=OUT/'official.jsonl'
    if path.exists():raise RuntimeError('La evidencia ya existe; no se sobrescribe.')
    rows=[]
    with tempfile.TemporaryDirectory(prefix='timi-synthetic-') as folder:
        root=Path(folder);guard=CostGuard(root/'budget.sqlite3',daily_budget_usd=Decimal('0.025'),monthly_budget_usd=Decimal('0.025'))
        real,_=ProviderFactory.build(guard)
        if real.name!='deepseek' or not getattr(real,'_api_key',None) or real.external_financial_data_allowed:raise RuntimeError('DeepSeek privado no disponible')
        provider=SyntheticDeepSeek(real)
        for index,(kind,phrase,expected) in enumerate(CASES,1):
            for prompt in ('P00','P01','P02'):
                row=evaluate(index,kind,phrase,expected,prompt,provider,guard,root);rows.append(row)
                with path.open('a',encoding='utf8') as file:file.write(json.dumps(row,ensure_ascii=False)+'\n')
                print(index,prompt,row['status'],'API',row['provider_calls'],'OK',row['success'],flush=True)
        metrics={}
        for prompt in ('P00','P01','P02'):
            selected=[r for r in rows if r['prompt']==prompt];calls=sum(len(r['trace']) for r in selected);correct=sum(r['matching_calls'] for r in selected)
            metrics[prompt]={'cases':len(selected),'successes':sum(r['success'] for r in selected),'cases_with_provider_call':sum(r['provider_calls']>0 for r in selected),'tool_calls':calls,'matching_calls':correct,'tool_precision':correct/calls if calls else None,'mean_iterations':statistics.mean(r['iterations'] for r in selected),'median_seconds':statistics.median(r['elapsed_seconds'] for r in selected),'input_tokens':sum(r['input_tokens'] for r in selected),'output_tokens':sum(r['output_tokens'] for r in selected),'hallucination_cases_detected':sum(bool(r['unsupported_currency_literals']) for r in selected),'estimated_cost_usd':str(sum((Decimal(r['estimated_cost_usd']) for r in selected),Decimal(0)))}
        metrics['budget']=guard.usage_summary();(OUT/'metrics.json').write_text(json.dumps(metrics,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps(metrics,ensure_ascii=False),flush=True)
if __name__=='__main__':main()
