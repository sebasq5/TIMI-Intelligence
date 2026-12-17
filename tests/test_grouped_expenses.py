import datetime as dt
from agent.conversation import _period
from finance.grouped_expenses import group, requested_shape
from finance.habits import merchant_key, pattern_id


def test_period_and_structured_intent():
    assert _period('últimos tres meses', dt.date(2026,12,16)) == ('2026-09-16','2026-12-16')
    assert _period('noviembre de 2026', dt.date(2026,12,16)) == ('2026-11-01','2026-11-30')
    assert _period('mes anterior', dt.date(2026,1,15)) == ('2025-12-01','2025-12-31')
    assert requested_shape('cinco principales destinatarios')['limit'] == 5
    assert requested_shape('gastos agrupados por subcategoría')['dimension'] == 'subcategory'
    assert requested_shape('gastos por categoría')['dimension'] == 'category'


def test_groups_keep_unknowns_and_filter_without_inventing_identities():
    rows=[dict(id='gmail:1',tx_type='EXPENSE',amount_cents=400,merchant='ALFA',entity='BANCO',category='Alimentación'),
          dict(id='gmail:2',tx_type='EXPENSE',amount_cents=600,merchant='ALFA',entity='OTRO',category='Alimentación'),
          dict(id='gmail:3',tx_type='EXPENSE',amount_cents=1000,merchant='PAGO',entity='BANCO',category='Transporte')]
    snap={'records':rows,'audit':{'errors':[],'gaps':[]}}
    result=group(snap,'recipient',limit=2,category_filter='alimentacion')
    assert result['total_cents']==1000 and result['group_count']==2
    assert [v['amount_cents'] for v in result['groups']]==[600,400]
    assert sum(v['percentage'] for v in result['groups'])==100
    assert group(snap,'account')['groups'][0]['name']=='Cuenta no identificada'
    assert group(snap,'recipient')['groups'][0]['name']=='Sin destinatario identificable'


def test_subcategory_requires_confirmed_matching_evidence():
    row=dict(id='gmail:1',tx_type='EXPENSE',amount_cents=100,merchant='ALFA',entity='BANCO',category='Sin clasificar')
    snap={'records':[row],'audit':{'errors':[],'gaps':[]}}
    key=pattern_id(merchant_key(row))
    assert group(snap,'subcategory',decisions={key:{'status':'observed','subcategory':'Almuerzo'}})['groups'][0]['name']=='Sin subcategoría identificada'
    assert group(snap,'subcategory',decisions={key:{'status':'confirmed','subcategory':'Almuerzo'}})['groups'][0]['name']=='Almuerzo'
