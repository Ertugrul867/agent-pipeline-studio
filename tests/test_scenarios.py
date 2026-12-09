import pytest

from app.scenarios import Expr, fmt_date, fmt_eur, parse_eur


def test_expr_evaluates_rules():
    ctx = {'order': {'total': 389.0, 'delivered_days': 19}, 'x': None}
    assert Expr('order.total > 250 and order.delivered_days <= 30')(ctx) is True
    assert Expr('round(order.total * 0.5, 2)')(ctx) == 194.5
    assert Expr('missing(x)')(ctx) is True


def test_expr_missing_values_yield_none_not_errors():
    assert Expr('order.total > 250')({}) is None
    assert Expr('a + 1')({'a': None}) is None


@pytest.mark.parametrize('src', ["__import__('os').system('id')", 'open("x")', '[x for x in y]', 'lambda: 1', 'a if b else c', 'x[0]'])
def test_expr_rejects_unsafe_code(src):
    with pytest.raises(ValueError):
        Expr(src)


def test_dutch_formatting():
    assert fmt_eur(2450) == '€ 2.450,00'
    assert fmt_date('2026-11-27') == '27 november 2026'
    assert parse_eur('2.450,00') == 2450.0


def test_all_scenarios_load_and_are_consistent(scenarios):
    assert list(scenarios) == ['klantenservice', 'hr', 'finance']
    for sc in scenarios.values():
        ids = set(sc.intents)
        for m in sc.config['inbox']:
            assert m['expect']['intent'] in ids
            names = {n for n, _ in sc.documents}
            assert set(m['expect']['docs']) <= names, m['id']


def test_extract_and_lookup_chain_records(scenarios):
    sc = scenarios['klantenservice']
    text = 'Bestelling ORD-24817 graag retour.'
    f = sc.extract({'from': 'Sanne.DeVries@Example.nl', 'subject': 'Retour', 'body': text})
    assert f['sender'] == 'sanne.devries@example.nl' and f['sender_domain'] == 'example.nl'
    _, calls = sc.lookup(f, text)
    assert [(c['table'], c['key'], c['found']) for c in calls] == [
        ('orders', 'ORD-24817', True), ('customers', 'sanne.devries@example.nl', True)]
