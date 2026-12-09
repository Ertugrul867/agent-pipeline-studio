'use strict';
/* Agent Pipeline Studio — front-end. No framework, no build step. All user data is rendered with textContent. */

const $ = id => document.getElementById(id);
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'dataset') Object.assign(node.dataset, v);
    else node.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return node;
}
const ICON = {
  chev: '<svg viewBox="0 0 24 24" class="chev ico"><path d="m9 6 6 6-6 6"/></svg>',
  check: '✓', warn: '!', x: '✕', skip: '–',
};
function svg(html) { const t = document.createElement('template'); t.innerHTML = html; return t.content.firstChild; } // static strings only

// ------------------------------------------------------------------ state & storage
const SID = localStorage.getItem('aps-session') || (() => { const id = crypto.randomUUID(); localStorage.setItem('aps-session', id); return id; })();
const state = {
  config: null, scenarios: [], scenario: null, current: null, busy: false,
  results: {},        // message id -> {run, events}
  composed: JSON.parse(localStorage.getItem('aps-composed') || '{}'),
  sources: {},        // citation id -> popover data
  settings: Object.assign({provider: 'demo', model: {}, embed: {}}, JSON.parse(localStorage.getItem('aps-settings') || '{}')),
};
const keyStore = () => (localStorage.getItem('aps-remember') === '1' ? localStorage : sessionStorage);
const getKey = p => localStorage.getItem('aps-key-' + p) || sessionStorage.getItem('aps-key-' + p) || '';
function setKey(p, key, remember) {
  localStorage.removeItem('aps-key-' + p); sessionStorage.removeItem('aps-key-' + p);
  localStorage.setItem('aps-remember', remember ? '1' : '0');
  if (key) keyStore().setItem('aps-key-' + p, key);
}
function providerHeaders(s = state.settings, key = getKey(s.provider)) {
  const h = {'X-Session': SID, 'X-Provider': s.provider};
  if (s.provider !== 'demo') {
    if (key) h['X-Api-Key'] = key;
    if (s.model[s.provider]) h['X-Model'] = s.model[s.provider];
    if (s.embed[s.provider] !== undefined) h['X-Embed-Model'] = s.embed[s.provider];
  }
  return h;
}

// ------------------------------------------------------------------ API
async function api(path, opts = {}) {
  const res = await fetch(path, {...opts, headers: {...providerHeaders(), ...(opts.body && !(opts.body instanceof FormData) ? {'Content-Type': 'application/json'} : {}), ...(opts.headers || {})}});
  let body = null; try { body = await res.json(); } catch { /* empty */ }
  if (!res.ok) throw Error(body && typeof body.detail === 'string' ? body.detail : `Verzoek mislukt (${res.status}).`);
  return body;
}
async function stream(path, payload, onEvent, headers = providerHeaders()) {
  const res = await fetch(path, {method: 'POST', headers: {...headers, 'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
  if (!res.ok) { let d; try { d = (await res.json()).detail; } catch { /* */ } throw Error(typeof d === 'string' ? d : `Verzoek mislukt (${res.status}).`); }
  const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = '';
  for (;;) {
    const {value, done} = await reader.read(); if (done) break;
    buf += dec.decode(value, {stream: true});
    let i; while ((i = buf.indexOf('\n\n')) >= 0) { const chunk = buf.slice(0, i); buf = buf.slice(i + 2); if (chunk.startsWith('data: ')) await onEvent(JSON.parse(chunk.slice(6))); }
  }
}
function toast(msg, bad = false) { const t = $('toast'); t.textContent = msg; t.className = 'toast' + (bad ? ' bad' : ''); t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => { t.hidden = true; }, 3800); }
const sleep = ms => new Promise(r => setTimeout(r, ms));

// ------------------------------------------------------------------ formatting helpers
const ROUTE = {
  uitvoeren: {cls: 'ok', short: 'Klaar', icon: '✓'}, meer_info: {cls: 'info', short: 'Info nodig', icon: '?'},
  escaleren: {cls: 'esc', short: 'Tweede controle', icon: '⇡'}, afwijzen: {cls: 'warn', short: 'Afwijzen', icon: '✕'},
  blokkeren: {cls: 'bad', short: 'Geblokkeerd', icon: '⛔'},
};
const SEV = {info: ['info', 'info'], needs_info: ['info', 'info nodig'], escalate: ['esc', 'escalatie'], reject: ['warn', 'afwijzing'], critical: ['bad', 'kritiek']};
const FIELD_LABEL = {sender: 'Afzender', sender_domain: 'Domein', bedrag: 'Bedrag', dagen: 'Dagen', iban: 'IBAN'};
function fmtVal(v) { if (v === null || v === undefined || v === '') return '—'; if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v.toLocaleString('nl-NL', {minimumFractionDigits: 2, maximumFractionDigits: 2}); return String(v); }
function avatarColor(s) { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) % 360; return `hsl(${h} 55% 52%)`; }
function initials(from) { const n = (from || '?').split('@')[0].split(/[._-]/).filter(Boolean); return ((n[0] || '?')[0] + (n[1] ? n[1][0] : '')).toUpperCase(); }
function idChip(id) { return el('span', {class: 'id ' + id[0], dataset: {ref: id}, text: id}); }
function kv(obj, labels = {}) {
  const dl = el('dl', {class: 'kv'});
  for (const [k, v] of Object.entries(obj)) dl.append(el('dt', {text: labels[k] || k}), el('dd', {text: fmtVal(v)}));
  return dl;
}

// ------------------------------------------------------------------ boot
async function boot() {
  state.config = await api('/api/config');
  state.scenarios = await api('/api/scenarios');
  $('scenarioSwitch').replaceChildren(...state.scenarios.map(s => el('button', {dataset: {id: s.id}, text: s.name, title: s.tagline, onclick: () => selectScenario(s.id)})));
  renderProviderPill();
  buildSteps();
  // Deep link: #run=<message id> opens that example message and runs the pipeline, e.g. #run=ks-2
  const target = new URLSearchParams(location.hash.slice(1)).get('run');
  const owner = target && state.scenarios.find(s => s.messages.includes(target));
  await selectScenario(owner ? owner.id : localStorage.getItem('aps-scenario') || state.scenarios[0].id);
  refreshAudit();
  if (owner) { selectMessage(inboxMessages().find(m => m.id === target)); runPipeline(); }
}

// ------------------------------------------------------------------ tabs
document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.toggle('active', x === t));
  document.querySelectorAll('.view').forEach(v => { v.hidden = v.id !== 'view-' + t.dataset.tab; });
  if (t.dataset.tab === 'audit') refreshAudit();
}));

// ------------------------------------------------------------------ scenarios & inbox
async function selectScenario(id) {
  if (state.busy) return toast('Wacht tot de huidige run klaar is.');
  if (!state.scenarios.some(s => s.id === id)) id = state.scenarios[0].id;
  localStorage.setItem('aps-scenario', id);
  state.scenario = await api('/api/scenarios/' + id);
  document.querySelectorAll('#scenarioSwitch button').forEach(b => b.classList.toggle('active', b.dataset.id === id));
  $('company').textContent = `${state.scenario.company} · demodatum ${new Date(state.scenario.reference_date).toLocaleDateString('nl-NL', {day: 'numeric', month: 'long', year: 'numeric'})}`;
  $('scenarioTagline').textContent = state.scenario.tagline;
  state.current = null;
  renderInbox(); resetWorkbench(); renderKnowledge();
  const first = inboxMessages()[0]; if (first) selectMessage(first);
}
const inboxMessages = () => [...state.scenario.inbox, ...(state.composed[state.scenario.id] || [])];

function renderInbox() {
  $('inboxList').replaceChildren(...inboxMessages().map(m => {
    const res = state.results[m.id]; const run = res && res.run;
    let chip = null;
    if (run && run.outcome) chip = el('span', {class: 'chip ' + (run.outcome.decision === 'approve' ? 'ok' : ''), text: run.outcome.decision === 'approve' ? 'Afgehandeld' : 'Afgewezen'});
    else if (run) chip = el('span', {class: 'chip ' + ROUTE[run.decision.route].cls, text: ROUTE[run.decision.route].short});
    return el('button', {class: 'mail' + (state.current && state.current.id === m.id ? ' active' : ''), onclick: () => selectMessage(m)},
      el('div', {class: 'row'}, el('span', {class: 'avatar', style: `background:${avatarColor(m.from)}`, text: initials(m.from)}), el('span', {class: 'from', text: m.from}), chip),
      el('b', {text: m.subject || '(geen onderwerp)'}), el('p', {text: m.body}));
  }));
}

function selectMessage(m) {
  if (state.busy) return;
  state.current = m;
  renderInbox();
  $('msgSubject').textContent = m.subject || '(geen onderwerp)';
  $('msgFrom').textContent = `Van ${m.from}`;
  $('msgBody').textContent = m.body; $('msgBodyWrap').hidden = false;
  $('runBtn').disabled = false;
  const res = state.results[m.id];
  if (res) { buildSteps(); for (const ev of res.events) updateStep(ev, false); openSteps(['guardrails', 'decision']); $('timer').textContent = `${res.run.ms} ms`; renderResult(res.run); }
  else { buildSteps(); $('timer').textContent = ''; renderEmptyResult(); }
}

function resetWorkbench() {
  $('msgSubject').textContent = 'Kies een bericht'; $('msgFrom').textContent = 'Selecteer links een bericht en start de pipeline.';
  $('msgBodyWrap').hidden = true; $('runBtn').disabled = true; $('timer').textContent = '';
  buildSteps(); renderEmptyResult();
}

// ------------------------------------------------------------------ pipeline view
function buildSteps() {
  $('steps').replaceChildren(...state.config.steps.map((s, i) => {
    const li = el('li', {class: 'step idle', id: 'step-' + s.id},
      el('div', {class: 'badge', text: String(i + 1)}),
      el('div', {class: 'card'},
        el('div', {class: 'card-head', onclick: () => li.classList.toggle('open')},
          el('b', {text: s.label}), el('span', {class: 'summary', text: 'Wacht'}), el('span', {class: 'ms'}), svg(ICON.chev)),
        el('div', {class: 'detail'})));
    return li;
  }));
}
function openSteps(ids) { document.querySelectorAll('.step').forEach(li => li.classList.toggle('open', ids.includes(li.id.slice(5)))); }

function updateStep(ev, animate = true) {
  const li = $('step-' + ev.id); if (!li) return;
  const idx = state.config.steps.findIndex(s => s.id === ev.id);
  li.className = 'step ' + ev.status + (li.classList.contains('open') ? ' open' : '');
  li.querySelector('.summary').textContent = ev.summary || '';
  li.querySelector('.ms').textContent = ev.ms !== undefined ? `${ev.ms} ms` : '';
  const badge = li.querySelector('.badge');
  badge.textContent = {done: ICON.check, warn: ICON.warn, error: ICON.x, skipped: ICON.skip}[ev.status] || String(idx + 1);
  if (ev.status !== 'running') {
    li.querySelector('.detail').replaceChildren(renderDetail(ev.id, ev.data || {}));
    if (animate) { document.querySelectorAll('.step.open').forEach(x => x !== li && x.classList.remove('open')); li.classList.add('open'); li.scrollIntoView({block: 'nearest', behavior: 'smooth'}); }
  }
}

function hitCard(h) {
  const ranks = [h.bm25_rank ? `BM25 #${h.bm25_rank} (${h.bm25})` : 'BM25 —', h.vector !== null && h.vector !== undefined ? (h.vector_rank ? `vector #${h.vector_rank} (${h.vector})` : 'vector —') : null].filter(Boolean).join(' · ');
  return el('div', {class: 'hit'},
    el('div', {class: 'hit-head'}, idChip(h.id), el('span', {class: 'src', text: `${h.doc}${h.section ? ' › ' + h.section : ''}`}),
      el('span', {class: 'bar', style: 'max-width:90px'}, el('i', {style: `width:${Math.round(h.score * 100)}%`})), el('span', {class: 'mono', text: h.score.toFixed(2)})),
    el('p', {text: h.text}), el('div', {class: 'ranks', text: `${ranks} · fusiescore ${h.score.toFixed(2)}${h.origin === 'upload' ? ' · eigen upload' : ''}`}));
}

function renderDetail(id, d) {
  const box = el('div');
  if (id === 'intake') {
    const fields = Object.fromEntries(Object.entries(d.fields || {}).filter(([, v]) => v !== null && v !== ''));
    box.append(el('p', {class: 'muted', style: 'margin:0 0 8px;font-size:12.5px', text: 'Velden met vaste patronen uit de tekst gehaald, niet door een taalmodel. Zo zijn ID\'s en bedragen reproduceerbaar.'}), kv(fields, FIELD_LABEL));
    if ((d.injection || []).length) box.append(el('div', {class: 'alert bad', text: `Mogelijke promptinjectie: ${d.injection.map(x => `"${x}"`).join(', ')}. Het bericht wordt als data behandeld; de vangrails blokkeren uitvoering.`}));
  } else if (id === 'classify') {
    box.append(el('div', {class: 'score-row'}, el('span', {class: 'chip accent', text: d.label}), el('span', {class: 'bar'}, el('i', {style: `width:${Math.round((d.confidence || 0) * 100)}%`})), el('span', {class: 'mono', text: `${Math.round((d.confidence || 0) * 100)}%`})));
    box.append(el('p', {style: 'margin:8px 0 4px', text: d.reason || ''}), el('small', {text: `Methode: ${d.method}`}));
    if (d.scores) { const max = Math.max(1, ...Object.values(d.scores)); box.append(el('div', {style: 'margin-top:8px'}, ...Object.entries(d.scores).map(([k, v]) => el('div', {class: 'score-row'}, el('span', {text: k}), el('span', {class: 'bar'}, el('i', {style: `width:${v / max * 100}%`})), el('span', {class: 'mono', text: String(v)}))))); }
  } else if (id === 'retrieve') {
    box.append(el('div', {}, el('span', {class: 'chip accent', text: d.method})));
    if (d.query_terms) box.append(el('div', {class: 'terms'}, el('small', {text: 'Zoektermen na stemming:'}), ...d.query_terms.map(t => el('code', {text: t}))));
    (d.hits || []).forEach(h => box.append(hitCard(h)));
  } else if (id === 'lookup') {
    (d.calls || []).forEach(c => box.append(el('div', {class: 'call'}, el('span', {class: c.found ? 'yes' : 'no', text: c.found ? '✓' : '✕'}), el('span', {class: 'sys', text: c.system}),
      el('code', {text: `${c.table}[${c.key ?? '—'}] via ${c.via}`}), c.record ? idChip(c.record) : el('span', {class: 'chip', text: 'niet gevonden'}))));
    (d.records || []).forEach(r => box.append(el('div', {class: 'record'}, el('div', {class: 'record-head'}, idChip(r.id), el('span', {text: r.system})), kv(r.fields))));
    if (d.action) box.append(el('p', {class: 'muted', style: 'margin:10px 0 0;font-size:12.5px', text: `Actie "${d.action.type}" voorbereid uit systeemdata en vaste formules: bedragen komen nooit uit het taalmodel.`}));
  } else if (id === 'draft') {
    box.append(el('small', {text: `Methode: ${d.method || ''}`}));
    (d.body || []).forEach(s => box.append(el('div', {class: 'score-row', style: 'align-items:flex-start;margin:6px 0'}, el('span', {style: 'width:auto;white-space:normal;flex:1', text: s.text}), ...s.citations.map(idChip))));
    if (d.model_recommendation) box.append(el('p', {style: 'margin:8px 0 0'}, el('b', {text: 'Advies model: '}), `${d.model_recommendation}. ${d.rationale || ''}`));
    if ((d.problems || []).length) box.append(el('div', {class: 'alert warn', text: d.problems.join(' · ')}));
  } else if (id === 'guardrails') {
    (d.checks || []).forEach(c => box.append(el('div', {class: 'check'}, el('span', {class: 'mark ' + c.status, text: c.status === 'pass' ? '✓' : c.status === 'warn' ? '!' : '✕'}),
      el('div', {}, el('b', {}, c.name, ' ', c.severity ? el('span', {class: 'chip ' + SEV[c.severity][0], text: SEV[c.severity][1]}) : null), el('span', {text: c.detail}), c.rule ? el('code', {text: `regel: ${c.rule}`}) : null))));
  } else if (id === 'decision') {
    if (d.route) box.append(el('div', {}, el('span', {class: 'chip ' + ROUTE[d.route].cls, text: d.label})),
      el('ul', {style: 'margin:8px 0 0;padding-left:18px'}, ...(d.reasons || []).map(r => el('li', {text: r}))),
      el('small', {text: `Regels: ${d.rule_route || '—'} · model: ${d.model_route || 'n.v.t. (demo)'} · de strengste wint.`}));
  }
  return box;
}

$('runBtn').addEventListener('click', runPipeline);
async function runPipeline() {
  if (state.busy || !state.current) return;
  state.busy = true; $('runBtn').disabled = true; buildSteps(); renderEmptyResult(true);
  const msg = state.current; const events = []; const demo = state.settings.provider === 'demo';
  const t0 = performance.now(); const tick = setInterval(() => { $('timer').textContent = `${((performance.now() - t0) / 1000).toFixed(1)} s`; }, 100);
  try {
    await stream('/api/run', {scenario: state.scenario.id, message: {from: msg.from, subject: msg.subject, body: msg.body}}, async ev => {
      if (ev.type === 'step') { events.push(ev); updateStep(ev); if (demo && ev.status === 'running') await sleep(260); }
      else if (ev.type === 'result') { state.results[msg.id] = {run: ev.run, events}; clearInterval(tick); $('timer').textContent = `${ev.run.ms} ms server`; openSteps(['guardrails', 'decision']); renderResult(ev.run); renderInbox(); refreshAudit(); }
      else if (ev.type === 'error') { const running = document.querySelector('.step.running'); if (running) { running.className = 'step error open'; running.querySelector('.summary').textContent = ev.message; } throw Error(ev.message); }
    });
  } catch (e) { toast(e.message, true); renderEmptyResult(); refreshAudit(); }
  finally { clearInterval(tick); state.busy = false; $('runBtn').disabled = false; }
}

// ------------------------------------------------------------------ result & approval
function renderEmptyResult(running = false) {
  $('result').replaceChildren(el('div', {class: 'empty-state'}, el('div', {class: 'empty-illu'}),
    el('p', {text: running ? 'De pipeline draait. Volg elke stap in het midden…' : 'Na een run zie je hier de voorbereide actie, het onderbouwde concept en de beslissing van de vangrails. Niets wordt uitgevoerd zonder jouw goedkeuring.'})));
}

function registerSources(run) {
  state.sources = {M1: {title: `M1 · Bericht van ${run.message.from}`, text: run.message.body}};
  (run.hits || []).forEach(h => { state.sources[h.id] = {title: `${h.id} · ${h.doc}${h.section ? ' › ' + h.section : ''}`, text: h.text}; });
  (run.records || []).forEach(r => { state.sources[r.id] = {title: `${r.id} · ${r.system}`, fields: r.fields}; });
}

function renderResult(run) {
  registerSources(run);
  const d = run.decision; const r = ROUTE[d.route];
  const out = [];
  out.push(el('div', {class: 'route ' + d.route}, el('div', {class: 'big', text: r.icon}),
    el('div', {}, el('b', {text: d.label}), el('small', {text: `${run.intent.label} · ${run.provider}`}), el('ul', {}, ...d.reasons.map(x => el('li', {text: x}))))));
  if (run.action) {
    out.push(el('div', {class: 'box'}, el('div', {class: 'box-head'}, el('span', {text: 'Voorbereide actie'}), el('span', {class: 'chip accent', text: run.action.type})),
      el('div', {class: 'box-body'}, el('table', {class: 'fields'}, ...run.action.fields.map(f => el('tr', {}, el('td', {text: f.label}), el('td', {}, f.display || '—', el('span', {class: 'src', text: f.source}))))))));
  }
  if (run.draft) {
    const reply = el('div', {class: 'reply'});
    reply.append(run.draft.greeting, '\n\n');
    run.draft.body.forEach((s, i) => { reply.append(el('span', {class: 'sent'}, s.text, el('sup', {}, ...s.citations.map(idChip))), i < run.draft.body.length - 1 ? ' ' : ''); });
    reply.append('\n\n', run.draft.closing);
    const editor = el('textarea', {class: 'reply-edit', hidden: true}); editor.value = run.rendered || '';
    const editBtn = el('button', {class: 'ghost small', text: 'Bewerken', onclick: () => { const on = editor.hidden; editor.hidden = !on; reply.hidden = on; editBtn.textContent = on ? 'Voorbeeld' : 'Bewerken'; }});
    if (run.outcome) editBtn.disabled = true;
    out.push(el('div', {class: 'box'}, el('div', {class: 'box-head'}, el('span', {text: 'Conceptantwoord'}), editBtn), el('div', {class: 'box-body'}, reply, editor)));
    out.push(run.outcome ? renderOutcome(run.outcome) : renderApproval(run, editor));
  } else if (!run.outcome) {
    out.push(el('p', {class: 'muted', text: 'Geen geautomatiseerd concept: behandel dit bericht handmatig.'}));
  }
  $('result').replaceChildren(...out);
}

function renderApproval(run, editor) {
  const d = run.decision;
  const second = el('input', {type: 'checkbox', id: 'secondOk'});
  const note = el('input', {placeholder: 'Notitie voor het audit-log (optioneel)', maxlength: '1000'});
  const approve = el('button', {text: d.executes_action ? 'Goedkeuren & uitvoeren' : 'Goedkeuren & versturen'});
  const reject = el('button', {class: 'ghost', text: 'Afwijzen'});
  if (d.blocked) approve.disabled = true;
  async function decide(decision) {
    if (decision === 'approve' && d.needs_second_approval && !second.checked) return toast('Bevestig eerst de tweede controle.', true);
    approve.disabled = reject.disabled = true;
    try {
      const outcome = await api(`/api/runs/${run.id}/decision`, {method: 'POST', body: JSON.stringify({decision, reply: editor.value, note: note.value, second_approval: second.checked, reviewer: 'Demo-medewerker'})});
      run.outcome = outcome; renderResult(run); renderInbox(); refreshAudit();
      toast(decision === 'approve' ? 'Goedgekeurd en vastgelegd in het audit-log.' : 'Afgewezen en vastgelegd.');
    } catch (e) { toast(e.message, true); approve.disabled = d.blocked; reject.disabled = false; }
  }
  approve.addEventListener('click', () => decide('approve')); reject.addEventListener('click', () => decide('reject'));
  return el('div', {class: 'box'}, el('div', {class: 'box-head'}, el('span', {text: 'Mens in de lus'})),
    el('div', {class: 'box-body approve'},
      d.blocked ? el('div', {class: 'alert bad', style: 'margin:0', text: 'Geblokkeerd door een kritieke vangrail. Goedkeuren is niet mogelijk; handel dit bericht handmatig af of wijs het af.'}) : null,
      d.needs_second_approval ? el('label', {class: 'check-line', for: 'secondOk'}, second, 'Tweede controle: een teamleider heeft meegekeken') : null,
      !d.executes_action && !d.blocked ? el('small', {text: 'Bij goedkeuren wordt alleen het antwoord verstuurd; de actie wordt niet uitgevoerd.'}) : null,
      note, el('div', {class: 'actions'}, reject, approve)));
}

function renderOutcome(o) {
  const ok = o.decision === 'approve';
  return el('div', {class: 'outcome' + (ok ? '' : ' rejected')},
    el('b', {text: ok ? '✓ Afgehandeld (gesimuleerd)' : 'Afgewezen'}),
    el('small', {text: `${new Date(o.time).toLocaleTimeString('nl-NL')} · ${o.reviewer}${o.second_approval ? ' · met tweede controle' : ''}`}),
    el('ul', {},
      ok ? el('li', {text: o.reply_sent ? 'Antwoord in de outbox gezet' : 'Geen antwoord verstuurd'}) : el('li', {text: 'Er is niets verstuurd of uitgevoerd'}),
      o.action ? el('li', {text: `Actie uitgevoerd: ${o.action.type} (${Object.entries(o.action.fields).map(([k, v]) => `${k}: ${v}`).join(', ')})`}) : null,
      o.note ? el('li', {text: `Notitie: ${o.note}`}) : null));
}

// citation popovers
document.addEventListener('mouseover', e => {
  const chip = e.target.closest('.id[data-ref]'); const pop = $('popover');
  if (!chip) { pop.hidden = true; return; }
  const src = state.sources[chip.dataset.ref]; if (!src) return;
  pop.replaceChildren(el('b', {text: src.title}), src.fields ? kv(src.fields) : el('div', {text: src.text}));
  pop.hidden = false;
  const r = chip.getBoundingClientRect(); const w = Math.min(380, window.innerWidth - 20);
  pop.style.left = Math.max(10, Math.min(r.left, window.innerWidth - w - 10)) + 'px';
  const below = r.bottom + 8; pop.style.top = (below + pop.offsetHeight > window.innerHeight ? r.top - pop.offsetHeight - 8 : below) + 'px';
});

// ------------------------------------------------------------------ compose
$('composeBtn').addEventListener('click', () => { $('compose').hidden = false; $('cFrom').focus(); });
$('composeForm').addEventListener('submit', e => {
  e.preventDefault();
  const sid = state.scenario.id; const list = state.composed[sid] || (state.composed[sid] = []);
  const m = {id: `c-${sid}-${Date.now()}`, from: $('cFrom').value.trim(), subject: $('cSubject').value.trim(), body: $('cBody').value.trim()};
  list.push(m); localStorage.setItem('aps-composed', JSON.stringify(state.composed));
  $('compose').hidden = true; $('composeForm').reset();
  selectMessage(m); runPipeline();
});

// ------------------------------------------------------------------ knowledge
function renderKnowledge() {
  const s = state.scenario;
  $('docList').replaceChildren(...s.documents.map(d => el('button', {class: 'item', onclick: () => showDoc(d.name)}, el('span', {text: d.name}), el('span', {class: 'chip', text: `${d.chunks} passages`}))),
    ...s.uploads.map(name => el('button', {class: 'item', onclick: () => showDoc(name)}, el('span', {text: name}), el('span', {class: 'chip accent', text: 'upload'}))));
  $('tableList').replaceChildren(...s.tables.map(t => el('button', {class: 'item', onclick: () => showTable(t)}, el('span', {text: t.label}), el('span', {class: 'chip', text: `${t.rows} records`}))));
  $('clearUploads').hidden = !s.uploads.length;
  $('searchResults').replaceChildren(); $('docViewer').replaceChildren(); $('searchMethod').textContent = '';
}
async function showDoc(name) {
  try {
    const d = await api(`/api/scenarios/${state.scenario.id}/documents/${encodeURIComponent(name)}`);
    $('searchResults').replaceChildren();
    $('docViewer').replaceChildren(el('h3', {class: 'sub', text: `${d.name} · zo ziet de retriever het document`}),
      ...d.chunks.map(c => el('div', {class: 'doc-chunk'}, el('small', {}, idChip(c.id), ' ', c.section || ''), el('p', {text: c.text}))));
  } catch (e) { toast(e.message, true); }
}
async function showTable(t) {
  try {
    const {rows} = await api(`/api/scenarios/${state.scenario.id}/tables/${t.name}`);
    const cols = rows.length ? Object.keys(rows[0]) : [];
    $('tableTitle').textContent = t.label;
    $('tableView').replaceChildren(el('thead', {}, el('tr', {}, ...cols.map(c => el('th', {text: c})))), el('tbody', {}, ...rows.map(r => el('tr', {}, ...cols.map(c => el('td', {text: fmtVal(r[c])}))))));
    $('tableModal').hidden = false;
  } catch (e) { toast(e.message, true); }
}
$('searchForm').addEventListener('submit', async e => {
  e.preventDefault(); const q = $('searchInput').value.trim(); if (!q) return;
  try {
    const r = await api(`/api/scenarios/${state.scenario.id}/search`, {method: 'POST', body: JSON.stringify({query: q, k: 5})});
    $('docViewer').replaceChildren();
    $('searchMethod').textContent = `${r.method} · ${r.ms} ms`;
    $('searchResults').replaceChildren(el('div', {class: 'terms'}, el('small', {text: 'Zoektermen na stemming:'}), ...r.query_terms.map(t => el('code', {text: t}))),
      ...(r.hits.length ? r.hits.map(hitCard) : [el('p', {class: 'muted', text: 'Geen passages gevonden.'})]));
  } catch (err) { toast(err.message, true); }
});
async function uploadFiles(files) {
  files = [...files].filter(f => /\.(pdf|txt|md|csv)$/i.test(f.name));
  if (!files.length) return toast('Gebruik PDF, TXT, MD of CSV.', true);
  const data = new FormData(); files.forEach(f => data.append('files', f));
  try {
    const r = await api(`/api/scenarios/${state.scenario.id}/uploads`, {method: 'POST', body: data});
    state.scenario = await api('/api/scenarios/' + state.scenario.id); renderKnowledge(); refreshAudit();
    toast(`${files.length} document(en) toegevoegd · ${r.passages} passages. De pipeline doorzoekt ze vanaf nu mee.`);
  } catch (e) { toast(e.message, true); }
}
(() => {
  const zone = $('dropzone'); let depth = 0;
  const hasFiles = e => [...(e.dataTransfer?.types || [])].includes('Files');
  for (const t of ['dragover', 'drop']) window.addEventListener(t, e => { if (hasFiles(e)) e.preventDefault(); });
  zone.addEventListener('dragenter', e => { if (hasFiles(e)) { e.preventDefault(); depth++; zone.classList.add('dragging'); } });
  zone.addEventListener('dragleave', () => { if (--depth <= 0) { depth = 0; zone.classList.remove('dragging'); } });
  zone.addEventListener('drop', e => { if (!hasFiles(e)) return; e.preventDefault(); depth = 0; zone.classList.remove('dragging'); uploadFiles(e.dataTransfer.files); });
  $('fileInput').addEventListener('change', e => { uploadFiles(e.target.files); e.target.value = ''; });
})();
$('clearUploads').addEventListener('click', async () => {
  try { await api(`/api/scenarios/${state.scenario.id}/uploads`, {method: 'DELETE'}); state.scenario = await api('/api/scenarios/' + state.scenario.id); renderKnowledge(); refreshAudit(); toast('Uploads verwijderd.'); }
  catch (e) { toast(e.message, true); }
});

// ------------------------------------------------------------------ evaluation
function pct(x) { return `${Math.round(x * 100)}%`; }
$('evalBtn').addEventListener('click', async () => {
  const scope = $('evalScope').value === 'current' ? state.scenario.id : 'all';
  const demo = state.settings.provider === 'demo';
  if (!demo && !confirm('De evaluatie stuurt alle voorbeeldberichten naar het gekozen model. Dat verbruikt API-tegoed. Doorgaan?')) return;
  $('evalBtn').disabled = true; $('evalProgress').hidden = false; $('metrics').replaceChildren();
  const bar = $('evalProgress').firstElementChild; bar.style.width = '0';
  const head = el('thead', {}, el('tr', {}, ...['Bericht', 'Intentie', 'Gevonden bronnen (top 3)', 'Risico verwacht → gekregen', 'Route', 'Tijd'].map(t => el('th', {text: t}))));
  const body = el('tbody'); $('evalTable').replaceChildren(head, body);
  $('evalNotice').hidden = demo; $('evalNotice').textContent = demo ? '' : `Evaluatie met ${state.settings.provider}: elk bericht doorloopt de volledige pipeline.`;
  const mark = ok => el('span', {class: ok ? 'yes' : 'no', text: ok ? '✓ ' : '✕ '});
  try {
    await stream('/api/evaluate', {scenario: scope}, async ev => {
      if (ev.type === 'case') {
        bar.style.width = `${ev.n / ev.total * 100}%`; const c = ev.case;
        body.append(c.error ? el('tr', {}, el('td', {text: c.subject}), el('td', {colspan: '5', class: 'no', text: c.error})) :
          el('tr', {}, el('td', {}, el('b', {text: c.subject}), el('br'), el('small', {text: c.id})),
            el('td', {}, mark(c.intent_ok), c.intent, c.intent_ok ? '' : ` (verwacht ${c.intent_expected})`),
            el('td', {}, mark(c.hit_at_k), c.retrieved.join(', ')),
            el('td', {}, mark(c.risk_ok), `${c.risk_expected} → ${c.risk}`),
            el('td', {}, el('span', {class: 'chip ' + ROUTE[c.route].cls, text: ROUTE[c.route].short})),
            el('td', {class: 'mono', text: `${c.ms} ms`})));
      } else if (ev.type === 'summary') {
        const s = ev.summary;
        const tile = (label, value, sub) => el('div', {class: 'metric'}, el('small', {text: label}), el('strong', {text: value}), el('span', {text: sub}));
        $('metrics').replaceChildren(
          tile('Intentie', pct(s.intent_accuracy), 'juist geclassificeerd'), tile(`Hit@${s.k}`, pct(s.hit_at_k), 'juiste bron in top 3'),
          tile('MRR', s.mrr.toFixed(2), 'rang van eerste juiste bron'), tile('Beslissing', pct(s.decision_accuracy), 'risico juist ingeschat'),
          tile('Tegengehouden', `${s.risky_caught.stopped}/${s.risky_caught.total}`, 'risicovolle berichten'), tile('Doorlooptijd', `${s.avg_ms} ms`, `gemiddeld · ${s.provider}`));
        refreshAudit();
      }
    });
  } catch (e) { toast(e.message, true); }
  finally { $('evalBtn').disabled = false; setTimeout(() => { $('evalProgress').hidden = true; }, 600); }
});

// ------------------------------------------------------------------ audit
let auditCache = [];
async function refreshAudit() {
  try { auditCache = await api('/api/audit'); } catch { return; }
  $('auditCount').textContent = auditCache.length;
  $('auditList').replaceChildren(...(auditCache.length ? auditCache.map(a => {
    const {time, event, ...rest} = a;
    const meta = Object.entries(rest).filter(([, v]) => v !== null && v !== '' && v !== undefined).map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ');
    return el('div', {class: 'entry'}, el('time', {text: new Date(time).toLocaleString('nl-NL')}), el('b', {text: event}), el('span', {class: 'meta', text: meta}));
  }) : [el('div', {class: 'empty', text: 'Nog geen activiteit in deze sessie.'})]));
}
$('exportAudit').addEventListener('click', () => {
  const blob = new Blob([JSON.stringify(auditCache, null, 2)], {type: 'application/json'});
  const a = el('a', {href: URL.createObjectURL(blob), download: `audit-log-${new Date().toISOString().slice(0, 10)}.json`}); a.click(); URL.revokeObjectURL(a.href);
});

// ------------------------------------------------------------------ settings
const PROVIDER_INFO = {
  demo: {desc: 'Geen sleutel nodig. Trefwoorden, BM25 en sjablonen.', models: [], embeds: []},
  openai: {desc: 'GPT voor tekst, embeddings voor hybride zoeken.', models: ['gpt-4.1-mini', 'gpt-4.1', 'gpt-4o-mini'], embeds: ['text-embedding-3-small', 'text-embedding-3-large', ''], placeholder: 'sk-…'},
  anthropic: {desc: 'Claude voor tekst. Zoeken via BM25.', models: ['claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5'], embeds: [], placeholder: 'sk-ant-…'},
  ollama: {desc: 'Lokaal model: data verlaat je machine niet.', models: ['llama3.1', 'qwen2.5', 'mistral'], embeds: ['nomic-embed-text', 'mxbai-embed-large', '']},
};
let draft = null;
function renderProviderPill() {
  const p = state.config.providers.find(x => x.id === state.settings.provider) || state.config.providers[0];
  const model = state.settings.provider === 'demo' ? '' : ` · ${state.settings.model[p.id] || p.defaults.model}`;
  $('providerLabel').textContent = p.label.replace(' (geen taalmodel)', '') + model;
  $('providerPill').classList.toggle('live', state.settings.provider !== 'demo');
}
function openSettings() {
  draft = JSON.parse(JSON.stringify(state.settings));
  $('rememberKey').checked = localStorage.getItem('aps-remember') === '1';
  $('testResult').textContent = ''; renderSettings(); $('settings').hidden = false;
}
function renderSettings() {
  const p = draft.provider; const conf = state.config.providers.find(x => x.id === p); const info = PROVIDER_INFO[p];
  $('providerCards').replaceChildren(...state.config.providers.map(x => el('button', {class: 'pcard' + (x.id === p ? ' active' : ''), type: 'button', onclick: () => { saveDraftFields(); draft.provider = x.id; renderSettings(); }},
    el('b', {text: x.label}), el('span', {text: PROVIDER_INFO[x.id].desc}))));
  $('providerFields').hidden = p === 'demo';
  if (p === 'demo') return;
  const needsKey = conf.needs_key;
  $('apiKeyLabel').hidden = $('apiKey').parentElement.hidden = $('rememberKey').parentElement.hidden = !needsKey;
  $('apiKey').value = (draft._key || {})[p] ?? getKey(p); $('apiKey').placeholder = info.placeholder || '';
  $('serverKeyHint').hidden = !(needsKey && conf.server_key);
  $('serverKeyHint').textContent = 'Op de server staat een sleutel in .env. Laat dit veld leeg om die te gebruiken.';
  $('modelInput').value = draft.model[p] || conf.defaults.model;
  $('modelOptions').replaceChildren(...info.models.map(m => el('option', {value: m})));
  $('embedWrap').hidden = !info.embeds.length;
  $('embedInput').value = draft.embed[p] !== undefined ? draft.embed[p] : conf.defaults.embed;
  $('embedOptions').replaceChildren(...info.embeds.filter(Boolean).map(m => el('option', {value: m})));
  $('providerHint').textContent = {
    openai: 'Maak een sleutel aan op platform.openai.com en zet daar tegoed op (los van ChatGPT Plus). Laat het embeddingmodel leeg om alleen BM25 te gebruiken.',
    anthropic: 'Maak een sleutel aan in de Claude Console (console.anthropic.com). Anthropic heeft geen embeddings, dus het zoeken gebeurt met BM25.',
    ollama: `Installeer Ollama, voer "ollama pull ${draft.model.ollama || conf.defaults.model}" en "ollama pull ${conf.defaults.embed}" uit. Server: ${state.config.ollama_url}.`,
  }[p];
}
function saveDraftFields() {
  const p = draft.provider; if (p === 'demo') return;
  draft.model[p] = $('modelInput').value.trim();
  if (!$('embedWrap').hidden) draft.embed[p] = $('embedInput').value.trim();
  draft._key = draft._key || {}; draft._key[p] = $('apiKey').value.trim();
}
$('providerPill').addEventListener('click', openSettings);
$('toggleKey').addEventListener('click', () => { const k = $('apiKey'); k.type = k.type === 'password' ? 'text' : 'password'; $('toggleKey').textContent = k.type === 'password' ? 'Toon' : 'Verberg'; });
$('testProvider').addEventListener('click', async () => {
  saveDraftFields(); const out = $('testResult'); out.className = 'test-result'; out.textContent = 'Testen…';
  const key = (draft._key || {})[draft.provider] ?? getKey(draft.provider);
  try {
    const res = await fetch('/api/provider/test', {method: 'POST', headers: providerHeaders(draft, key)});
    const body = await res.json(); if (!res.ok) throw Error(body.detail || 'Test mislukt');
    out.className = 'test-result ok'; out.textContent = '✓ ' + body.message;
  } catch (e) { out.className = 'test-result bad'; out.textContent = '✕ ' + e.message; }
});
$('saveSettings').addEventListener('click', () => {
  saveDraftFields(); const keys = draft._key || {}; delete draft._key;
  for (const [p, k] of Object.entries(keys)) setKey(p, k, $('rememberKey').checked);
  state.settings = draft; localStorage.setItem('aps-settings', JSON.stringify(draft));
  $('settings').hidden = true; renderProviderPill(); toast(`Ingesteld: ${$('providerLabel').textContent}`);
});

// close overlays
document.querySelectorAll('.overlay').forEach(o => o.addEventListener('click', e => { if (e.target === o || e.target.closest('[data-close]')) o.hidden = true; }));
document.addEventListener('keydown', e => { if (e.key === 'Escape') document.querySelectorAll('.overlay').forEach(o => { o.hidden = true; }); });

boot().catch(e => toast('Starten mislukt: ' + e.message, true));
