from gmail_integration.statement_verifier import parse_statement_text


def test_first_debit_uses_opening_balance():
    text = '''Saldo inicial 100.00
Total créditos 0
Total débitos 2.00
Saldo final 98.00
01-ene  REF0001  CARGO 2.00  98.00'''
    s = parse_statement_text('a', 'b', 'bank', text, b'%PDF-fixture')
    assert s.movements[0].signed_cents == -200
    assert s.running_balance_verified


def test_report_separate_debit_and_credit_columns():
    text = '''Saldo inicial 100.00
Total créditos 5.00
Total débitos 12.00
Saldo final 93.00
Fecha  N° Documento  Descripción  Débito  Crédito  Saldo
01/01/2026  REF0001  PAGO COMERCIO  -12  0  88
02/01/2026  REF0002  RECARGA DE SALDO  0  5  93'''
    s = parse_statement_text('a', 'b', 'bank', text, b'%PDF-fixture')
    assert [m.signed_cents for m in s.movements] == [-1200, 500]
    assert s.running_balance_verified
