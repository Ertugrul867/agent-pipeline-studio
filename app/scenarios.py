"""Scenario packs: knowledge base, structured 'systems' (CSV tables), lookups, actions and business rules.
A scenario is plain JSON + files, so a new department or company is configuration, not code."""
from __future__ import annotations

import ast
import csv
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .rag import Chunk, Index, chunk_document

ROOT = Path(__file__).resolve().parent.parent / 'scenarios'
MONTHS = ['januari', 'februari', 'maart', 'april', 'mei', 'juni', 'juli', 'augustus', 'september', 'oktober', 'november', 'december']
_DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_NUM = re.compile(r'^-?\d+(\.\d+)?$')


# ---------------------------------------------------------------- safe expressions
class Expr:
    """Tiny, safe expression language for rules and computed fields, e.g.
    `action.bedrag > 250`, `missing(order)`, `round(abs(a.x - b.y) / b.y * 100, 1)`.
    Only names, attribute access, literals, comparisons, boolean and arithmetic operators
    and a few whitelisted functions are allowed. Anything involving a missing value yields None."""

    FUNCS = {'abs': abs, 'round': round, 'min': min, 'max': max, 'missing': lambda v: v is None or v == ''}
    BIN = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b}
    CMP = {ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b, ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b,
           ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b}

    def __init__(self, source: str):
        self.source = source
        self.tree = ast.parse(source, mode='eval').body
        self._check(self.tree)

    def _check(self, node):
        allowed = (ast.Name, ast.Attribute, ast.Constant, ast.Compare, ast.BoolOp, ast.UnaryOp, ast.BinOp, ast.Call,
                   ast.Load, ast.And, ast.Or, ast.Not, ast.USub, *self.BIN, *self.CMP)
        for n in ast.walk(node):
            if not isinstance(n, allowed):
                raise ValueError(f'Niet toegestaan in expressie: {type(n).__name__} in "{self.source}"')
            if isinstance(n, ast.Call) and not (isinstance(n.func, ast.Name) and n.func.id in self.FUNCS):
                raise ValueError(f'Onbekende functie in "{self.source}"')

    def __call__(self, ctx: dict):
        try:
            return self._eval(self.tree, ctx)
        except (TypeError, ZeroDivisionError):
            return None

    def _eval(self, n, ctx):
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name):
            return ctx.get(n.id)
        if isinstance(n, ast.Attribute):
            base = self._eval(n.value, ctx)
            return base.get(n.attr) if isinstance(base, dict) else None
        if isinstance(n, ast.Call):
            args = [self._eval(a, ctx) for a in n.args]
            if n.func.id == 'missing':
                return self.FUNCS['missing'](args[0])
            if any(a is None for a in args):
                return None
            return self.FUNCS[n.func.id](*args)
        if isinstance(n, ast.UnaryOp):
            v = self._eval(n.operand, ctx)
            if isinstance(n.op, ast.Not):
                return not v
            return None if v is None else -v
        if isinstance(n, ast.BoolOp):
            if isinstance(n.op, ast.And):
                v = True
                for x in n.values:
                    v = self._eval(x, ctx)
                    if not v:
                        return v
                return v
            for x in n.values:
                v = self._eval(x, ctx)
                if v:
                    return v
            return v
        if isinstance(n, ast.BinOp):
            a, b = self._eval(n.left, ctx), self._eval(n.right, ctx)
            return None if a is None or b is None else self.BIN[type(n.op)](a, b)
        if isinstance(n, ast.Compare):
            left = self._eval(n.left, ctx)
            for op, right_node in zip(n.ops, n.comparators):
                right = self._eval(right_node, ctx)
                if left is None or right is None:
                    if type(op) in (ast.Eq, ast.NotEq):
                        ok = self.CMP[type(op)](left, right)
                    else:
                        return None
                else:
                    ok = self.CMP[type(op)](left, right)
                if not ok:
                    return False
                left = right
            return True
        raise ValueError('unreachable')


# ---------------------------------------------------------------- formatting
def fmt_eur(v) -> str:
    if v is None:
        return ''
    s = f'{float(v):,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f'€ {s}'


def fmt_date(v) -> str:
    if not v or not _DATE.match(str(v)):
        return str(v or '')
    d = date.fromisoformat(v)
    return f'{d.day} {MONTHS[d.month - 1]} {d.year}'


def fmt(value, kind: str | None) -> str:
    if value is None:
        return ''
    if kind == 'eur':
        return fmt_eur(value)
    if kind == 'date':
        return fmt_date(value)
    if kind == 'pct':
        return f'{value:.1f}%'.replace('.', ',')
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def coerce(value: str):
    value = value.strip()
    if _NUM.match(value) and not (len(value) > 1 and value.startswith('0') and '.' not in value):
        return float(value) if '.' in value else int(value)
    return value


def parse_eur(text: str) -> float:
    """'5.000,00' -> 5000.0, '86,40' -> 86.4, '129.95' -> 129.95"""
    if ',' in text:
        return float(text.replace('.', '').replace(',', '.'))
    if re.fullmatch(r'\d{1,3}(\.\d{3})+', text):
        return float(text.replace('.', ''))
    return float(text)


# ---------------------------------------------------------------- scenario
@dataclass
class Scenario:
    id: str
    config: dict
    tables: dict = field(default_factory=dict)        # name -> {key: row}
    documents: list = field(default_factory=list)     # (name, text)
    index: Index | None = None
    reference: date = date.today()

    @property
    def intents(self) -> dict:
        return {i['id']: i for i in self.config['intents']}

    def summary(self) -> dict:
        c = self.config
        return {
            'id': self.id, 'name': c['name'], 'tagline': c['tagline'], 'company': c['company'],
            'reference_date': c['reference_date'],
            'intents': [{'id': i['id'], 'label': i['label'], 'action': i['action']['type']} for i in c['intents']],
            'tables': [{'name': n, 'label': t.get('label', n), 'rows': len(self.tables[n])} for n, t in c['tables'].items()],
            'documents': [{'name': n, 'chunks': sum(1 for ch in self.index.chunks if ch.doc == n)} for n, _ in self.documents],
            'inbox': [{k: m[k] for k in ('id', 'from', 'subject', 'body')} for m in c['inbox']],
        }

    def enrich(self, row: dict) -> dict:
        """Add `<field>_days` (days since a date field, relative to the scenario's reference date)."""
        out = dict(row)
        for k, v in row.items():
            if isinstance(v, str) and _DATE.match(v):
                out[f'{k}_days'] = (self.reference - date.fromisoformat(v)).days
        return out

    def extract(self, message: dict) -> dict:
        text = f"{message.get('subject', '')}\n{message.get('body', '')}"
        sender = (message.get('from') or '').strip().lower()
        fields = {'sender': sender, 'sender_domain': sender.rsplit('@', 1)[-1] if '@' in sender else ''}
        for name, spec in self.config.get('extract', {}).items():
            m = re.search(spec['pattern'], text, re.IGNORECASE)
            if not m:
                fields[name] = None
                continue
            raw = m.group(1)
            if spec.get('type') == 'eur':
                fields[name] = parse_eur(raw)
            elif spec.get('type') == 'int':
                fields[name] = int(raw)
            elif spec.get('type') == 'iban':
                fields[name] = re.sub(r'\s+', '', raw).upper()
            else:
                fields[name] = raw
        return fields

    def lookup(self, message_fields: dict, text: str) -> tuple[dict, list[dict]]:
        """Run the scenario's lookups in order. Returns (context, calls) where calls documents every tool call."""
        ctx: dict = {'message': message_fields}
        calls = []
        for spec in self.config.get('lookups', []):
            table = self.tables[spec['table']]
            key, how = None, ''
            if 'pattern' in spec:
                m = re.search(spec['pattern'], text, re.IGNORECASE)
                key, how = (m.group(0).upper() if m else None), f"patroon {spec['pattern']}"
            else:
                for path in (spec.get('path'), spec.get('fallback')):
                    if path:
                        key = Expr(path)(ctx)
                        how = path
                        if key:
                            break
            row = table.get(str(key).lower() if key is not None else None) if key else None
            ctx[spec['name']] = self.enrich(row) if row else None
            calls.append({'name': spec['name'], 'table': spec['table'], 'system': self.config['tables'][spec['table']].get('label', spec['table']),
                          'key': key, 'via': how, 'found': row is not None})
        return ctx, calls


def _load(path: Path) -> Scenario:
    config = json.loads((path / 'scenario.json').read_text(encoding='utf-8'))
    sc = Scenario(config['id'], config, reference=date.fromisoformat(config['reference_date']))
    for name, spec in config['tables'].items():
        with open(path / 'data' / spec['file'], encoding='utf-8') as f:
            rows = [{k: coerce(v) for k, v in r.items()} for r in csv.DictReader(f)]
        sc.tables[name] = {str(r[spec['key']]).lower(): r for r in rows}
    chunks: list[Chunk] = []
    for doc in sorted((path / 'docs').iterdir()):
        text = doc.read_text(encoding='utf-8')
        sc.documents.append((doc.name, text))
        chunks += chunk_document(doc.name, [(1, text)], start_id=len(chunks) + 1)
    sc.index = Index(chunks)
    # Validate every expression once at startup, so a typo in a scenario fails fast.
    for intent in config['intents']:
        for f in intent['action']['fields']:
            Expr(f['expr'])
        for r in intent['rules']:
            Expr(r['when'])
        for t in intent.get('demo_reply', []):
            if 'if' in t:
                Expr(t['if'])
    return sc


def load_all(root: Path = ROOT) -> dict[str, Scenario]:
    order = ['klantenservice', 'hr', 'finance']
    found = {p.name: _load(p) for p in root.iterdir() if (p / 'scenario.json').exists()}
    return {k: found[k] for k in sorted(found, key=lambda k: order.index(k) if k in order else 99)}
