from benchmarks.v110_acceptance import _seed_synthetic_db
from finance.personal_intelligence import PersonalFinancialIntelligence
from agent.personal_narrative import render_personal, money


def test_simple_response_preserves_verified_values_and_uncertainty(tmp_path):
    path = tmp_path / 'fixture.sqlite3'
    _seed_synthetic_db(path)
    snap = PersonalFinancialIntelligence(path).snapshot('owner_demo', '2026-09-16', '2026-12-16')
    message = render_personal(snap, ['resumen_financiero'])
    assert money(snap['facts']['total_income_cents']) in message
    assert money(snap['facts']['total_expense_cents']) in message
    assert 'saldo bancario' in message
    if snap['audit']['gaps']:
        assert 'incompleta' in message
    assert 'intervalos' not in message


def test_contradictory_data_never_produces_totals(tmp_path):
    path = tmp_path / 'fixture.sqlite3'
    _seed_synthetic_db(path)
    snap = PersonalFinancialIntelligence(path).snapshot('owner_demo', '2026-09-16', '2026-12-16')
    snap['audit']['errors'].append(['example'])
    assert 'contradictoria' in render_personal(snap, ['resumen_financiero'])
    assert '$' not in render_personal(snap, ['resumen_financiero'])


def test_deterministic_reply_keeps_uncertainty_and_calculation():
    from agent.personal_narrative import present_deterministic
    original = {'intent': 'TOTAL_EXPENSES', 'status': 'PARTIAL',
                'period_start': '2026-12-01', 'period_end': '2027-01-01',
                'exact_amount_cents': 4321, 'pending_count': 1,
                'audit': {'uncertain': ['no_date']}, 'natural_reply': 'Cálculo original'}
    result = present_deterministic(original)
    assert '$43,21' in result['natural_reply']
    assert '2026-12-31' in result['natural_reply']
    assert 'incompletos' in result['natural_reply']
    assert 'pendientes' in result['natural_reply']
    assert 'fecha fiable' in result['natural_reply']
    assert result['calculation_details'] == 'Cálculo original'
    assert original['natural_reply'] == 'Cálculo original'
