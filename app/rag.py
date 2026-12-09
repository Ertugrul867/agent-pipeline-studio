"""Retrieval pipeline: section- and sentence-aware chunking, BM25 with Dutch stemming,
optional dense embeddings, reciprocal rank fusion and near-duplicate removal."""
from __future__ import annotations

import io
import math
import re
from collections import Counter
from dataclasses import dataclass, field

import snowballstemmer

MAX_CHARS = 1000
STOP = set((
    'de het een van voor in op en of wat welke wanneer hoe is zijn met ik we waarom wie waar waardoor waarbij '
    'waarin hoeveel zo dit dat deze die dan als om te aan bij door naar uit over tot ook maar niet geen wel nog '
    'al er hier daar je jij u hij zij ze wij ons onze mijn jouw haar hun hen wordt worden werd was waren heeft '
    'hebben had kan kunnen moet moeten zal zullen zou zouden mag wil willen doet doen zich dus omdat want '
    'eigenlijk heel erg graag hallo hoi beste groet groeten vriendelijke dank bedankt '
    'the a an is are was were be been to of for in on and or with what which when how do does can please why '
    'who where this that these those it its as at by from not but if than then there their they he she you '
    'your our my me us i we'
).split())
_stemmer = snowballstemmer.stemmer('dutch')
_WORD = re.compile(r'[^\W_]+', re.UNICODE)


def tokens(text: str) -> list[str]:
    """Lowercase, drop stopwords, stem (Dutch Snowball). IDs and numbers are kept as-is."""
    out = []
    for w in _WORD.findall(text.lower()):
        if w in STOP:
            continue
        out.append(w if w.isdigit() else _stemmer.stemWord(w))
    return out


# ---------------------------------------------------------------- chunking
SENTENCE = re.compile(r'\S.*?(?:[.!?]+[¹²³⁴⁵⁶⁷⁸⁹⁰"\'”’)\]]*(?=\s|$)|$)')


def _sentence_spans(text: str, size: int) -> list[tuple[int, int]]:
    spans = []
    for m in SENTENCE.finditer(text):
        start, end = m.start(), m.end()
        while end - start > size:  # very long sentence: split at a word boundary
            cut = text.rfind(' ', start + 1, start + size + 1)
            if cut <= start:
                cut = start + size
            spans.append((start, cut))
            start = cut
            while start < end and text[start] == ' ':
                start += 1
        if end > start:
            spans.append((start, end))
    return spans


def chunk_text(text: str, size: int = 700, overlap: int = 120) -> list[str]:
    """Pack whole sentences into chunks of at most `size` characters; repeat trailing
    sentences (up to `overlap` characters) at the start of the next chunk."""
    if not 0 <= overlap < size <= MAX_CHARS:
        raise ValueError('Invalid chunk settings')
    text = re.sub(r'\s+', ' ', text).strip()
    spans = _sentence_spans(text, size)
    chunks, first, new, n = [], 0, 0, len(spans)
    while new < n:
        if spans[new][1] - spans[first][0] > size:
            first = new
        last = new
        while last + 1 < n and spans[last + 1][1] - spans[first][0] <= size:
            last += 1
        chunks.append(text[spans[first][0]:spans[last][1]])
        new, prev, first = last + 1, first, last + 1
        while first - 1 > prev and spans[last][1] - spans[first - 1][0] <= overlap:
            first -= 1
    return chunks


def markdown_sections(markdown: str) -> list[tuple[str, str]]:
    """Split markdown into (heading path, body) pairs so every chunk knows its section."""
    sections, path, body = [], [], []

    def flush():
        text = ' '.join(body).strip()
        if text:
            sections.append((' › '.join(path), text))
        body.clear()

    for line in markdown.splitlines():
        m = re.match(r'^(#{1,6})\s+(.*)', line)
        if m:
            flush()
            level = len(m.group(1))
            path[:] = path[:level - 1] + [m.group(2).strip()]
        else:
            body.append(line.strip())
    flush()
    return sections


@dataclass
class Chunk:
    id: str
    doc: str
    section: str
    text: str
    page: int = 1
    origin: str = 'kennisbank'

    def public(self) -> dict:
        return {'id': self.id, 'doc': self.doc, 'section': self.section, 'text': self.text, 'page': self.page, 'origin': self.origin}


def extract_text(name: str, data: bytes) -> list[tuple[int, str]]:
    """Return (page, text) pairs for a supported upload."""
    ext = name.rsplit('.', 1)[-1].lower()
    if ext == 'pdf':
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError('Versleutelde PDF wordt niet ondersteund.')
        if len(reader.pages) > 100:
            raise ValueError('PDF heeft meer dan 100 pagina\'s.')
        return [(i + 1, p.extract_text() or '') for i, p in enumerate(reader.pages)]
    if ext in ('txt', 'md', 'csv'):
        return [(1, data.decode('utf-8-sig'))]
    raise ValueError('Ondersteund: PDF, TXT, MD en CSV.')


def chunk_document(name: str, pages: list[tuple[int, str]], origin: str = 'kennisbank', start_id: int = 1, prefix: str = 'S') -> list[Chunk]:
    chunks: list[Chunk] = []
    is_md = name.lower().endswith('.md')
    for page, text in pages:
        sections = markdown_sections(text) if is_md else [('', text)]
        for section, body in sections:
            for passage in chunk_text(body):
                chunks.append(Chunk(f'{prefix}{start_id + len(chunks)}', name, section, passage, page, origin))
    return chunks


# ---------------------------------------------------------------- ranking
class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.2, b: float = 0.75):
        self.docs = [Counter(d) for d in docs]
        self.lengths = [len(d) for d in docs]
        self.avg = (sum(self.lengths) / len(docs)) if docs else 0
        self.k1, self.b = k1, b
        df = Counter(t for d in self.docs for t in d)
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        terms = set(query)
        out = []
        for d, length in zip(self.docs, self.lengths):
            s = 0.0
            for t in terms:
                f = d.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * length / (self.avg or 1)))
            out.append(s)
        return out


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
    return dot / norm if norm else 0.0


def shingles(text: str, n: int = 3) -> set:
    words = _WORD.findall(text.lower())
    return {tuple(words[i:i + n]) for i in range(max(1, len(words) - n + 1))}


def is_duplicate(a: set, b: set, threshold: float = 0.5) -> bool:
    small = min(len(a), len(b))
    return bool(small) and len(a & b) / small >= threshold


@dataclass
class Index:
    chunks: list[Chunk]
    bm25: BM25 = field(init=False)
    vectors: dict = field(default_factory=dict, init=False)  # embedder cache key -> list of vectors

    def __post_init__(self):
        self.bm25 = BM25([tokens(f'{c.section} {c.text}') for c in self.chunks])

    def ensure_vectors(self, embedder) -> list[list[float]]:
        key = embedder.cache_key
        if key not in self.vectors:
            self.vectors[key] = embedder.embed([f'{c.section}\n{c.text}' for c in self.chunks])
            if len(self.vectors[key]) != len(self.chunks):
                raise ValueError('Ongeldig antwoord van de embeddingprovider.')
        return self.vectors[key]


RRF_K = 60


def retrieve(index: Index, query: str, k: int = 4, embedder=None) -> dict:
    """Hybrid retrieval. Returns {'method', 'hits': [...], 'query_terms'}.
    BM25 and (optionally) embeddings are fused with reciprocal rank fusion; RRF needs no score calibration."""
    q = tokens(query)
    if not index.chunks or not q:
        return {'method': 'bm25', 'hits': [], 'query_terms': q}
    lex = index.bm25.scores(q)
    rankings = {'bm25': sorted((i for i, s in enumerate(lex) if s > 0), key=lambda i: -lex[i])}
    dense = None
    if embedder is not None:
        vecs = index.ensure_vectors(embedder)
        qv = embedder.embed([query])[0]
        dense = [cosine(qv, v) for v in vecs]
        rankings['vector'] = sorted((i for i, s in enumerate(dense) if s > 0.2), key=lambda i: -dense[i])
    fused: dict[int, float] = {}
    ranks: dict[str, dict[int, int]] = {}
    for name, order in rankings.items():
        ranks[name] = {i: r + 1 for r, i in enumerate(order)}
        for r, i in enumerate(order):
            fused[i] = fused.get(i, 0.0) + 1 / (RRF_K + r + 1)
    order = sorted(fused, key=lambda i: -fused[i])
    top = max(fused.values()) if fused else 1
    hits, seen = [], []
    for i in order:
        if len(hits) >= k:
            break
        sh = shingles(index.chunks[i].text)
        if any(is_duplicate(sh, other) for other in seen):
            continue
        seen.append(sh)
        hit = index.chunks[i].public()
        hit.update({
            'score': round(fused[i] / top, 3),
            'bm25': round(lex[i], 3), 'bm25_rank': ranks['bm25'].get(i),
            'vector': round(dense[i], 3) if dense else None, 'vector_rank': ranks.get('vector', {}).get(i),
        })
        hits.append(hit)
    return {'method': 'hybride (BM25 + embeddings, RRF)' if dense else 'BM25 met Nederlandse stemming', 'hits': hits, 'query_terms': q}


def best_sentence(passages: list[dict], hint: str) -> tuple[str, str] | None:
    """Pick the sentence from the retrieved passages that best matches `hint` (used by the extractive demo)."""
    want = Counter(tokens(hint))
    best, best_score = None, 0.0
    for p in passages:
        for m in SENTENCE.finditer(p['text']):
            sent = m.group().strip()
            have = Counter(tokens(sent))
            overlap = sum(min(c, have[t]) for t, c in want.items())
            score = overlap / (1 + 0.02 * len(sent))
            if overlap and score > best_score:
                best, best_score = (sent, p['id']), score
    return best
