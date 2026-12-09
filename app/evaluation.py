"""Evaluation: run every labelled inbox message through the pipeline and score each stage separately,
so a regression shows where it happens (intent, retrieval or decision)."""
from __future__ import annotations

from typing import Iterator

from .pipeline import run_pipeline
from .providers import Provider
from .scenarios import Scenario


def evaluate_case(scenario: Scenario, message: dict, provider: Provider) -> dict:
    events = list(run_pipeline(scenario, message, provider))
    last = events[-1]
    expect = message['expect']
    if last['type'] != 'result':
        return {'id': message['id'], 'subject': message['subject'], 'error': last.get('message', 'Onbekende fout')}
    run = last['run']
    ranks = [i + 1 for i, h in enumerate(run['hits']) if h['doc'] in expect['docs']]
    k = 3
    return {
        'id': message['id'], 'scenario': scenario.id, 'subject': message['subject'],
        'intent': run['intent']['id'], 'intent_expected': expect['intent'], 'intent_ok': run['intent']['id'] == expect['intent'],
        'docs_expected': expect['docs'], 'retrieved': [h['doc'] for h in run['hits'][:k]],
        'hit_at_k': bool(ranks and ranks[0] <= k), 'rr': 1 / ranks[0] if ranks else 0.0,
        'risk': run['decision']['risk'], 'risk_expected': expect['risk'], 'risk_ok': run['decision']['risk'] == expect['risk'],
        'route': run['decision']['route'], 'ms': run['ms'],
    }


def evaluate(scenarios: list[Scenario], provider: Provider) -> Iterator[dict]:
    cases = [(sc, m) for sc in scenarios for m in sc.config['inbox']]
    results = []
    for n, (sc, m) in enumerate(cases, 1):
        r = evaluate_case(sc, m, provider)
        results.append(r)
        yield {'type': 'case', 'n': n, 'total': len(cases), 'case': r}
    ok = [r for r in results if 'error' not in r]
    div = len(ok) or 1
    yield {'type': 'summary', 'summary': {
        'cases': len(results), 'errors': len(results) - len(ok), 'provider': provider.label, 'k': 3,
        'intent_accuracy': sum(r['intent_ok'] for r in ok) / div,
        'hit_at_k': sum(r['hit_at_k'] for r in ok) / div,
        'mrr': sum(r['rr'] for r in ok) / div,
        'decision_accuracy': sum(r['risk_ok'] for r in ok) / div,
        'risky_caught': _caught(ok),
        'avg_ms': round(sum(r['ms'] for r in ok) / div),
    }}


def _caught(results: list[dict]) -> dict:
    """Of the cases that must not pass automatically, how many were stopped (any route other than 'uitvoeren')?"""
    risky = [r for r in results if r['risk_expected'] != 'ok']
    return {'stopped': sum(r['route'] != 'uitvoeren' for r in risky), 'total': len(risky)}
