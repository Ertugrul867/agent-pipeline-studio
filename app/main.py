"""FastAPI app: scenarios, live pipeline runs (Server-Sent Events), human approval, audit log and evaluation."""
from __future__ import annotations

import json
import os
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .evaluation import evaluate
from .pipeline import STEPS, run_pipeline
from .providers import DEFAULT_MODELS, LABELS, Provider, ProviderError, make_provider, server_key
from .rag import Index, chunk_document, extract_text, retrieve
from .scenarios import load_all

load_dotenv()
BASE = Path(__file__).resolve().parent.parent
SCENARIOS = load_all()
MAX_UPLOAD = 5 * 1024 * 1024
MAX_UPLOAD_CHUNKS = 150

app = FastAPI(title='Agent Pipeline Studio', version='1.0.0')
app.mount('/static', StaticFiles(directory=BASE / 'static'), name='static')


@app.middleware('http')
async def revalidate_assets(request, call_next):
    """Browsers must revalidate the page and its assets, so a code change shows up on a normal refresh."""
    response = await call_next(request)
    if request.url.path == '/' or request.url.path.startswith('/static/'):
        response.headers['Cache-Control'] = 'no-cache'
    return response


# ---------------------------------------------------------------- session state (in memory, per browser)
class Sessions:
    def __init__(self, limit: int = 200):
        self.data: OrderedDict[str, dict] = OrderedDict()
        self.limit = limit

    def get(self, sid: str | None) -> dict:
        sid = (sid or 'anon')[:64]
        if sid not in self.data:
            self.data[sid] = {'uploads': {}, 'runs': {}, 'audit': []}
            while len(self.data) > self.limit:
                self.data.popitem(last=False)
        self.data.move_to_end(sid)
        return self.data[sid]


SESSIONS = Sessions()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def audit(state: dict, event: str, **details):
    state['audit'].insert(0, {'time': now(), 'event': event, **details})
    del state['audit'][500:]


def provider_from(x_provider, x_api_key, x_model, x_embed_model) -> Provider:
    try:
        return make_provider(x_provider or 'demo', x_api_key or '', x_model or '', x_embed_model)
    except ProviderError as e:
        raise HTTPException(400, str(e)) from e


def scenario_or_404(sid: str):
    if sid not in SCENARIOS:
        raise HTTPException(404, 'Onbekend scenario')
    return SCENARIOS[sid]


def sse(events):
    for ev in events:
        yield f'data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n'


# ---------------------------------------------------------------- pages & config
@app.get('/')
def home():
    return FileResponse(BASE / 'static' / 'index.html')


@app.get('/api/config')
def config():
    return {
        'steps': [{'id': i, 'label': label} for i, label in STEPS],
        'providers': [{'id': p, 'label': LABELS[p], 'defaults': DEFAULT_MODELS.get(p, {'model': '', 'embed': ''}),
                       'server_key': bool(server_key(p)), 'needs_key': p in ('openai', 'anthropic')} for p in LABELS],
        'ollama_url': os.getenv('OLLAMA_URL', 'http://127.0.0.1:11434'),
    }


@app.get('/api/scenarios')
def scenarios():
    return [{'id': s.id, 'name': s.config['name'], 'tagline': s.config['tagline'], 'messages': [m['id'] for m in s.config['inbox']]}
            for s in SCENARIOS.values()]


@app.get('/api/scenarios/{sid}')
def scenario(sid: str, x_session: Annotated[str | None, Header()] = None):
    sc = scenario_or_404(sid)
    out = sc.summary()
    extra = SESSIONS.get(x_session)['uploads'].get(sid)
    out['uploads'] = sorted({c.doc for c in extra.chunks}) if extra else []
    return out


@app.get('/api/scenarios/{sid}/tables/{table}')
def table(sid: str, table: str):
    sc = scenario_or_404(sid)
    if table not in sc.tables:
        raise HTTPException(404, 'Onbekende tabel')
    return {'rows': list(sc.tables[table].values())}


@app.get('/api/scenarios/{sid}/documents/{name}')
def document(sid: str, name: str, x_session: Annotated[str | None, Header()] = None):
    sc = scenario_or_404(sid)
    extra = SESSIONS.get(x_session)['uploads'].get(sid)
    chunks = [c for c in sc.index.chunks + (extra.chunks if extra else []) if c.doc == name]
    if not chunks:
        raise HTTPException(404, 'Document niet gevonden')
    return {'name': name, 'chunks': [c.public() for c in chunks]}


class SearchBody(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    k: int = Field(default=5, ge=1, le=10)


@app.post('/api/scenarios/{sid}/search')
def search_kb(sid: str, body: SearchBody,
              x_session: Annotated[str | None, Header()] = None, x_provider: Annotated[str | None, Header()] = None,
              x_api_key: Annotated[str | None, Header()] = None, x_model: Annotated[str | None, Header()] = None,
              x_embed_model: Annotated[str | None, Header()] = None):
    sc = scenario_or_404(sid)
    provider = provider_from(x_provider, x_api_key, x_model, x_embed_model)
    t = time.perf_counter()
    try:
        result = retrieve(sc.index, body.query, body.k, provider.embedder)
        extra = SESSIONS.get(x_session)['uploads'].get(sid)
        if extra:
            more = retrieve(extra, body.query, body.k, provider.embedder)['hits']
            result['hits'] = sorted(result['hits'] + more, key=lambda h: -h['score'])[:body.k]
    except ProviderError as e:
        raise HTTPException(502, str(e)) from e
    result['ms'] = round((time.perf_counter() - t) * 1000)
    return result


@app.post('/api/scenarios/{sid}/uploads')
async def upload(sid: str, files: Annotated[list[UploadFile], File()], x_session: Annotated[str | None, Header()] = None):
    scenario_or_404(sid)
    state = SESSIONS.get(x_session)
    if not 1 <= len(files) <= 8:
        raise HTTPException(400, 'Upload één tot acht bestanden.')
    current = state['uploads'].get(sid)
    chunks = list(current.chunks) if current else []
    total, names = 0, []
    try:
        for f in files:
            data = await f.read(MAX_UPLOAD + 1)
            total += len(data)
            if total > MAX_UPLOAD:
                raise ValueError('Totaal groter dan 5 MB.')
            name = (f.filename or 'document.txt')[:120]
            chunks = [c for c in chunks if c.doc != name]
            chunks += chunk_document(name, extract_text(name, data), origin='upload', start_id=len(chunks) + 1, prefix='U')
            names.append(name)
        if len(chunks) > MAX_UPLOAD_CHUNKS:
            raise ValueError(f'Te veel tekst: maximaal {MAX_UPLOAD_CHUNKS} passages per scenario.')
        if not chunks:
            raise ValueError('Geen leesbare tekst gevonden. Gescande PDF\'s hebben eerst OCR nodig.')
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:
        raise HTTPException(400, 'Bestand kon niet worden gelezen.') from e
    finally:
        for f in files:
            await f.close()
    for i, c in enumerate(chunks, 1):  # renumber so IDs stay unique and stable
        c.id = f'U{i}'
    state['uploads'][sid] = Index(chunks)
    audit(state, 'Documenten toegevoegd', scenario=sid, documents=names, passages=len(chunks))
    return {'documents': sorted({c.doc for c in chunks}), 'passages': len(chunks)}


@app.delete('/api/scenarios/{sid}/uploads')
def clear_uploads(sid: str, x_session: Annotated[str | None, Header()] = None):
    state = SESSIONS.get(x_session)
    state['uploads'].pop(sid, None)
    audit(state, 'Uploads verwijderd', scenario=sid)
    return {'ok': True}


# ---------------------------------------------------------------- runs
class MessageIn(BaseModel):
    from_: str = Field(default='', alias='from', max_length=200)
    subject: str = Field(default='', max_length=300)
    body: str = Field(min_length=1, max_length=8000)


class RunBody(BaseModel):
    scenario: str
    message: MessageIn


@app.post('/api/run')
def run(body: RunBody,
        x_session: Annotated[str | None, Header()] = None, x_provider: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None, x_model: Annotated[str | None, Header()] = None,
        x_embed_model: Annotated[str | None, Header()] = None):
    sc = scenario_or_404(body.scenario)
    provider = provider_from(x_provider, x_api_key, x_model, x_embed_model)
    state = SESSIONS.get(x_session)
    message = {'from': body.message.from_, 'subject': body.message.subject, 'body': body.message.body}

    def events():
        for ev in run_pipeline(sc, message, provider, state['uploads'].get(sc.id)):
            if ev['type'] == 'result':
                r = ev['run']
                state['runs'][r['id']] = r
                while len(state['runs']) > 100:
                    state['runs'].pop(next(iter(state['runs'])))
                audit(state, 'Pipeline uitgevoerd', run=r['id'], scenario=sc.id, subject=message['subject'],
                      intent=r['intent']['label'], route=r['decision']['route'], provider=r['provider'], ms=r['ms'])
            elif ev['type'] == 'error':
                audit(state, 'Pipeline mislukt', scenario=sc.id, subject=message['subject'], error=ev['message'])
            yield ev

    return StreamingResponse(sse(events()), media_type='text/event-stream', headers={'Cache-Control': 'no-cache'})


class DecisionBody(BaseModel):
    decision: Literal['approve', 'reject']
    reply: str = Field(default='', max_length=8000)
    note: str = Field(default='', max_length=1000)
    second_approval: bool = False
    reviewer: str = Field(default='Medewerker', max_length=80)


@app.post('/api/runs/{run_id}/decision')
def decide(run_id: str, body: DecisionBody, x_session: Annotated[str | None, Header()] = None):
    state = SESSIONS.get(x_session)
    r = state['runs'].get(run_id)
    if not r:
        raise HTTPException(404, 'Run niet gevonden (verlopen of andere sessie).')
    if r.get('outcome'):
        raise HTTPException(409, 'Over deze run is al besloten.')
    d = r['decision']
    if body.decision == 'approve':
        if d.get('blocked'):
            raise HTTPException(409, 'Deze run is geblokkeerd door een vangrail en kan niet worden goedgekeurd.')
        if d.get('needs_second_approval') and not body.second_approval:
            raise HTTPException(409, 'Tweede controle vereist: bevestig dat een teamleider heeft meegekeken.')
    executed = body.decision == 'approve' and d.get('executes_action')
    outcome = {
        'decision': body.decision, 'time': now(), 'reviewer': body.reviewer, 'note': body.note,
        'second_approval': body.second_approval,
        'reply_sent': body.decision == 'approve' and bool(body.reply.strip()),
        'action_executed': bool(executed),
        'action': {'type': r['action']['type'], 'fields': {f['label']: f['display'] for f in r['action']['fields']}} if executed and r.get('action') else None,
        'reply': body.reply if body.decision == 'approve' else '',
    }
    r['outcome'] = outcome
    audit(state, 'Goedgekeurd' if body.decision == 'approve' else 'Afgewezen', run=run_id, scenario=r['scenario'],
          subject=r['message']['subject'], reviewer=body.reviewer, route=d['route'], note=body.note,
          action=outcome['action'], reply_sent=outcome['reply_sent'], edited=body.reply.strip() != r.get('rendered', '').strip())
    return outcome


@app.get('/api/audit')
def audit_log(x_session: Annotated[str | None, Header()] = None):
    return SESSIONS.get(x_session)['audit']


# ---------------------------------------------------------------- evaluation & provider test
class EvalBody(BaseModel):
    scenario: str = 'all'


@app.post('/api/evaluate')
def run_eval(body: EvalBody,
             x_session: Annotated[str | None, Header()] = None, x_provider: Annotated[str | None, Header()] = None,
             x_api_key: Annotated[str | None, Header()] = None, x_model: Annotated[str | None, Header()] = None,
             x_embed_model: Annotated[str | None, Header()] = None):
    provider = provider_from(x_provider, x_api_key, x_model, x_embed_model)
    chosen = list(SCENARIOS.values()) if body.scenario == 'all' else [scenario_or_404(body.scenario)]
    state = SESSIONS.get(x_session)

    def events():
        for ev in evaluate(chosen, provider):
            if ev['type'] == 'summary':
                s = ev['summary']
                audit(state, 'Evaluatie uitgevoerd', provider=s['provider'], cases=s['cases'],
                      intent=f"{s['intent_accuracy']:.0%}", hit_at_k=f"{s['hit_at_k']:.0%}", decision=f"{s['decision_accuracy']:.0%}")
            yield ev

    return StreamingResponse(sse(events()), media_type='text/event-stream', headers={'Cache-Control': 'no-cache'})


@app.post('/api/provider/test')
def test_provider(x_provider: Annotated[str | None, Header()] = None, x_api_key: Annotated[str | None, Header()] = None,
                  x_model: Annotated[str | None, Header()] = None, x_embed_model: Annotated[str | None, Header()] = None):
    provider = provider_from(x_provider, x_api_key, x_model, x_embed_model)
    if provider.is_demo:
        return {'ok': True, 'message': 'Demomodus: geen verbinding nodig.'}
    t = time.perf_counter()
    try:
        out = provider.generate('Antwoord met ok=true.', {'test': 'verbinding'},
                                {'type': 'object', 'additionalProperties': False, 'required': ['ok'], 'properties': {'ok': {'type': 'boolean'}}},
                                'ping', effort='low')
        msg = f'{provider.label} werkt'
        if provider.embedder:
            provider.embed(['test'])
            msg += f' · embeddings via {provider.embed_model}'
        elif provider.name == 'anthropic':
            msg += ' · zoeken met BM25 (Anthropic biedt geen embeddings)'
    except ProviderError as e:
        raise HTTPException(502, str(e)) from e
    return {'ok': bool(out.get('ok')), 'message': f'{msg} ({round((time.perf_counter() - t) * 1000)} ms).'}
