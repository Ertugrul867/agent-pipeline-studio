import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    c = TestClient(app)
    c.headers.update({'X-Session': str(uuid.uuid4()), 'X-Provider': 'demo'})
    return c


def sse(res):
    assert res.status_code == 200
    return [json.loads(line[6:]) for line in res.text.split('\n\n') if line.startswith('data: ')]


def run(client, scenario, mid):
    sc = client.get(f'/api/scenarios/{scenario}').json()
    m = next(x for x in sc['inbox'] if x['id'] == mid)
    events = sse(client.post('/api/run', json={'scenario': scenario, 'message': {k: m[k] for k in ('from', 'subject', 'body')}}))
    return events[-1]['run']


def test_config_and_pages(client):
    assert client.get('/').status_code == 200
    assert client.get('/').headers['cache-control'] == 'no-cache'
    cfg = client.get('/api/config').json()
    assert [p['id'] for p in cfg['providers']] == ['demo', 'openai', 'anthropic', 'ollama']
    assert len(cfg['steps']) == 7


def test_unknown_scenario_and_provider(client):
    assert client.get('/api/scenarios/nope').status_code == 404
    res = client.post('/api/run', json={'scenario': 'hr', 'message': {'body': 'x'}}, headers={'X-Provider': 'onbekend'})
    assert res.status_code == 400


def test_llm_provider_without_key_is_refused(client, monkeypatch):
    monkeypatch.setenv('ALLOW_SERVER_KEYS', '0')
    res = client.post('/api/provider/test', headers={'X-Provider': 'openai'})
    assert res.status_code == 400


def test_approve_flow_executes_action_and_audits(client):
    r = run(client, 'klantenservice', 'ks-1')
    assert r['decision']['route'] == 'uitvoeren'
    out = client.post(f"/api/runs/{r['id']}/decision", json={'decision': 'approve', 'reply': r['rendered']}).json()
    assert out['action_executed'] and out['reply_sent']
    assert client.post(f"/api/runs/{r['id']}/decision", json={'decision': 'approve'}).status_code == 409
    events = [a['event'] for a in client.get('/api/audit').json()]
    assert events[:2] == ['Goedgekeurd', 'Pipeline uitgevoerd']


def test_escalation_needs_second_approval(client):
    r = run(client, 'klantenservice', 'ks-2')
    assert r['decision']['needs_second_approval']
    url = f"/api/runs/{r['id']}/decision"
    assert client.post(url, json={'decision': 'approve'}).status_code == 409
    assert client.post(url, json={'decision': 'approve', 'second_approval': True}).status_code == 200


def test_blocked_run_cannot_be_approved(client):
    r = run(client, 'finance', 'fi-3')
    url = f"/api/runs/{r['id']}/decision"
    assert client.post(url, json={'decision': 'approve', 'second_approval': True}).status_code == 409
    assert client.post(url, json={'decision': 'reject'}).json()['action_executed'] is False


def test_runs_are_isolated_per_session(client):
    r = run(client, 'hr', 'hr-1')
    other = client.post(f"/api/runs/{r['id']}/decision", json={'decision': 'reject'}, headers={'X-Session': str(uuid.uuid4())})
    assert other.status_code == 404


def test_upload_is_searchable_and_removable(client):
    doc = b'# Fietsplan\n\nMedewerkers kunnen via het fietsplan elke drie jaar een fiets leasen tot 1500 euro.'
    res = client.post('/api/scenarios/hr/uploads', files=[('files', ('fietsplan.md', doc, 'text/markdown'))])
    assert res.status_code == 200 and res.json()['passages'] >= 1
    hits = client.post('/api/scenarios/hr/search', json={'query': 'fietsplan fiets leasen', 'k': 3}).json()['hits']
    assert hits[0]['doc'] == 'fietsplan.md' and hits[0]['id'].startswith('U')
    client.delete('/api/scenarios/hr/uploads')
    hits = client.post('/api/scenarios/hr/search', json={'query': 'fietsplan fiets leasen', 'k': 3}).json()['hits']
    assert all(h['doc'] != 'fietsplan.md' for h in hits)


def test_upload_rejects_unreadable_files(client):
    res = client.post('/api/scenarios/hr/uploads', files=[('files', ('leeg.txt', b'   ', 'text/plain'))])
    assert res.status_code == 400


def test_evaluate_streams_cases_and_summary(client):
    events = sse(client.post('/api/evaluate', json={'scenario': 'finance'}))
    assert [e['type'] for e in events].count('case') == 4
    assert events[-1]['summary']['decision_accuracy'] == 1
