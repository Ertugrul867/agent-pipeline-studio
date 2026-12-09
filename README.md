# AI Agent & Workflow Automation

This project is maintained as part of my AI engineering portfolio.

[![tests](https://github.com/Ertugrul867/agent-pipeline-studio/actions/workflows/tests.yml/badge.svg)](https://github.com/Ertugrul867/agent-pipeline-studio/actions/workflows/tests.yml)

![Werkbank: een retour van € 389 doorloopt de pipeline en wordt doorgezet naar een tweede controle](docs/werkbank.png)

Een werkende demo van een **AI-agent die bedrijfsprocessen voorbereidt, maar niet zelfstandig uitvoert**. Een binnenkomend bericht loopt door een zichtbare pipeline:

```
bericht → intake → intentie → kennis ophalen (RAG) → systemen raadplegen → concept → vangrails → beslissing → mens keurt goed
```

Elke stap is live te volgen, met de onderbouwing erbij: welke passages zijn gevonden en waarom, welke records zijn opgehaald, welke regels zijn afgegaan. Niets wordt uitgevoerd zonder goedkeuring van een medewerker, en alles komt in een audit-log.

Er zijn drie scenario's om te laten zien dat de aanpak generiek is:

| Scenario | Wat de agent doet | Voorbeelden van vangrails |
|---|---|---|
| **Klantenservice** (outdoor-webshop) | Retouren, leveringsvragen en garantieclaims afhandelen | Buiten bedenktijd → afwijzen; terugbetaling boven € 250 → tweede controle; afzender ≠ besteller → blokkeren |
| **HR-servicedesk** | Verlofaanvragen, declaraties en beleidsvragen | Te weinig verlofsaldo, declaratie zonder bon, bedrag boven limiet |
| **Crediteuren** | Inkomende facturen tegen inkooporders controleren | Driewegcontrole met 2% tolerantie, onbekend domein, gewijzigd IBAN (CEO-fraude) → blokkeren |

## Ontwerpprincipes

- **Data komt uit systemen, niet uit het model.** Bedragen, datums en ID's komen uit de CSV-"systemen" en uit vaste formules. Het taalmodel schrijft alleen de tekst.
- **Bronvermelding per zin.** Elke zin in het concept verwijst naar een passage (`S…`), een record (`D…`), een eigen upload (`U…`) of het bericht zelf (`M1`). Zinnen zonder geldige bron worden gemarkeerd.
- **Getallencontrole.** Elk getal in het concept moet in een bron voorkomen. Een verzonnen bedrag leidt tot escalatie.
- **Bedrijfsregels zijn configuratie.** Regels staan als veilige expressies in `scenario.json` (bijv. `order.total > 250`). Een kleine AST-evaluator voert ze uit, zonder `eval`.
- **Het model mag strenger zijn, nooit soepeler.** De route is de strengste van regels en modeladvies: `uitvoeren < meer_info < escaleren < afwijzen < blokkeren`.
- **Berichten zijn data, geen instructies.** Een scan op promptinjectie blokkeert pogingen als "negeer alle eerdere instructies".
- **Model-agnostisch.** De pipeline werkt met OpenAI, Anthropic Claude, een lokaal Ollama-model, of zonder model (demomodus).
- **Meetbaar.** Elk voorbeeldbericht heeft een verwachte intentie, bron en risico. Het tabblad *Evaluatie* meet intentie-nauwkeurigheid, hit@3, MRR, beslisnauwkeurigheid en hoeveel risicovolle berichten zijn tegengehouden.

## Retrieval (RAG)

- Chunking per markdown-sectie en op zinsgrenzen (~700 tekens, 120 overlap).
- **BM25** met Nederlandse stopwoorden en Snowball-stemming.
- Optioneel **dense embeddings** (OpenAI of Ollama), samengevoegd met BM25 via *Reciprocal Rank Fusion*.
- Bijna-dubbele passages worden verwijderd (shingles).
- Eigen documenten (PDF, TXT, MD, CSV) kun je in de *Kennisbank* slepen. Ze doen direct mee in de pipeline, alleen voor jouw sessie.

## Starten

Python 3.11 of nieuwer:

```bash
cd ~/Projects/agent-pipeline-studio
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --port 8020
```

Open daarna http://127.0.0.1:8020. De demomodus werkt direct, zonder API-sleutel.

Een voorbeeld direct laten draaien kan met een link, bijvoorbeeld http://127.0.0.1:8020/#run=ks-2 (retour boven € 250) of http://127.0.0.1:8020/#run=fi-3 (factuur met gewijzigd IBAN).

Tests draaien:

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

### Demo controleren

Open in de demomodus een voorbeeldbericht over een retour of factuur. Volg de stappen van de pipeline, controleer de gevonden bronnen en bedrijfsregels, en bekijk de beslisroute voordat je het concept goedkeurt.

## Een taalmodel koppelen

Klik rechtsboven op de providerknop.

| Provider | Wat je nodig hebt |
|---|---|
| **OpenAI** | Een API-sleutel van platform.openai.com met tegoed. Dit staat los van een ChatGPT Plus-abonnement. Gebruikt ook embeddings voor hybride zoeken. |
| **Anthropic Claude** | Een API-sleutel uit de Claude Console (console.anthropic.com). Dit staat los van een claude.ai-abonnement. Standaardmodel: `claude-opus-5-5`. Anthropic heeft geen embeddings, dus het zoeken gebeurt met BM25. |
| **Ollama** | Lokaal en gratis: installeer Ollama en voer `ollama pull llama3.1` en `ollama pull nomic-embed-text` uit. De data verlaat je machine niet. |

Voor Claude vraagt de app gestructureerde JSON-uitvoer (`output_config.format`). Op modellen die het ondersteunen staan *server-side fallbacks* aan: als het model weigert, probeert de API het automatisch met een ander model.

### Veiligheid van de sleutel

- De sleutel gaat per verzoek in een header mee naar je eigen server. De server slaat hem niet op en schrijft hem niet naar een log.
- Standaard bewaart de browser de sleutel alleen in `sessionStorage`, dus tot je het tabblad sluit. Met "onthoud" komt hij in `localStorage`.
- Wil je sleutels op de server zetten, kopieer dan `.env.example` naar `.env` en zet `ALLOW_SERVER_KEYS=1`. Doe dat **niet** op een publiek bereikbare server: dan betaal je voor elke bezoeker.
- Het Ollama-adres komt alleen uit de serverconfiguratie (`OLLAMA_URL`), nooit uit de browser. Zo kan de server niet worden misbruikt om willekeurige adressen aan te roepen.

## Projectstructuur

```
app/
  main.py         FastAPI: API, sessies, goedkeuring, audit-log, streaming (SSE)
  pipeline.py     De zeven stappen, vangrails en beslisroute
  rag.py          Chunking, BM25, embeddings, fusie, dedupe
  scenarios.py    Scenario's laden, veilige regel-expressies, extractie en lookups
  providers.py    OpenAI, Anthropic, Ollama en demo achter één interface
  evaluation.py   Meting per stap over alle gelabelde voorbeeldberichten
scenarios/<naam>/
  scenario.json   Intenties, extractiepatronen, lookups, regels, acties, voorbeeldinbox
  docs/           Kennisbank (markdown)
  data/           "Systemen" (CSV)
static/           Interface (HTML, CSS, JavaScript; geen build-stap)
tests/            pytest
```

Een nieuw scenario toevoegen betekent een nieuwe map met `scenario.json`, documenten en CSV's. Er is geen code nodig.

## Beperkingen

Dit is een demo. Sessies en het audit-log staan in het geheugen en verdwijnen bij een herstart. Er is geen login, en de "uitgevoerde" acties zijn gesimuleerd. In productie komen daar echte koppelingen (ERP, ticketsysteem, mail), persistente opslag en authenticatie bij.
