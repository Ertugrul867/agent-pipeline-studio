from app.rag import Index, chunk_document, chunk_text, is_duplicate, retrieve, shingles, tokens


def test_tokens_drop_stopwords_and_stem():
    out = tokens('De retourkosten voor de retourneren van bestellingen')
    assert 'de' not in out and 'voor' not in out
    assert any(t.startswith('bestelling') or t == 'bestel' for t in out)


def test_chunks_respect_size_and_overlap():
    text = ' '.join(f'Zin nummer {i} gaat over retourbeleid.' for i in range(80))
    chunks = chunk_text(text, size=300, overlap=60)
    assert len(chunks) > 3
    assert all(len(c) <= 360 for c in chunks)
    assert all(c.endswith('.') for c in chunks)  # cuts at sentence boundaries


def test_retrieve_finds_the_right_section():
    md = '# Beleid\n\n## Bedenktijd\nJe hebt 30 dagen bedenktijd na ontvangst.\n\n## Verzending\nWe leveren binnen 2 werkdagen met PostNL.'
    index = Index(chunk_document('beleid.md', [(1, md)]))
    res = retrieve(index, 'hoeveel dagen bedenktijd heb ik', k=2)
    assert res['method'].startswith('BM25')
    assert res['hits'][0]['section'].endswith('Bedenktijd')


def test_near_duplicates_detected():
    a = shingles('Klanten hebben 30 dagen bedenktijd vanaf de dag van levering.')
    b = shingles('Klanten hebben 30 dagen bedenktijd vanaf de dag van levering!')
    c = shingles('De garantie op ritsen bedraagt twee jaar.')
    assert is_duplicate(a, b) and not is_duplicate(a, c)
