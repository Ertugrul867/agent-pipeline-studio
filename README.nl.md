# AI Agent & Workflow Automation

[English](README.md) | **Nederlands**

Dit project hoort bij mijn AI-portfolio.

[![tests](https://github.com/Ertugrul867/agent-pipeline-studio/actions/workflows/tests.yml/badge.svg)](https://github.com/Ertugrul867/agent-pipeline-studio/actions/workflows/tests.yml)

![De werkbank: een retour van € 389 gaat door de stappen en gaat naar een tweede controle](docs/werkbank.png)

## Wat doet het?

Dit is een AI-agent die helpt met kantoorwerk. Er komt een bericht binnen, bijvoorbeeld een mail van een klant. De agent leest het bericht, zoekt de juiste informatie op en schrijft een antwoord. Een mens controleert het antwoord altijd voordat er iets gebeurt.

De agent volgt elke keer dezelfde stappen:

```
bericht → lezen → doel herkennen → documenten doorzoeken (RAG) → gegevens opzoeken → concept schrijven → veiligheidscontroles → beslissing → een mens keurt goed
```

Je kunt elke stap op het scherm volgen. Je ziet ook waarom de agent iets kiest: welke tekst hij vond, welke gegevens hij gebruikte en welke regels hij controleerde. Alles wordt bewaard in een logboek.

## Drie voorbeelden

Dezelfde agent werkt voor verschillende soorten werk:

| Voorbeeld | Wat de agent doet | Voorbeeld van een regel |
|---|---|---|
| **Klantenservice** (webshop) | Retouren, leveringsvragen en garantie | Een terugbetaling boven € 250 krijgt een tweede controle |
| **HR-servicedesk** | Verlof aanvragen en onkosten declareren | Een declaratie zonder bon wordt niet geaccepteerd |
| **Facturen** | Facturen vergelijken met bestellingen | Een gewijzigd rekeningnummer wordt geblokkeerd (mogelijke fraude) |

## Hoe blijft het veilig?

- **De getallen komen uit de gegevens, niet uit de AI.** Prijzen, datums en ordernummers komen uit de bestanden. De AI schrijft alleen de tekst.
- **Elke zin heeft een bron.** Je kunt op een zin klikken en zien waar hij vandaan komt. Een zin zonder bron wordt gemarkeerd.
- **Verzonnen getallen vallen op.** Elk getal in het antwoord moet in een bron staan.
- **De regels zijn makkelijk aan te passen.** De bedrijfsregels staan in een simpel instellingenbestand, bijvoorbeeld `order.total > 250`.
- **De AI mag strenger zijn, maar nooit soepeler.** De regels winnen altijd.
- **Een bericht kan de AI geen opdrachten geven.** Een bericht als "negeer alle instructies" wordt geblokkeerd.
- **Een mens beslist.** Er gebeurt niets zonder goedkeuring.

## Hoe werkt het zoeken? (RAG)

RAG betekent: eerst in de documenten zoeken, dan met die informatie het antwoord schrijven.

- De documenten worden in kleine stukken geknipt.
- De agent zoekt met **BM25**, een bekende zoekmethode. Hij begrijpt Nederlandse woordvormen, dus "retouren" vindt ook "retour".
- Je kunt ook **embeddings** aanzetten. Dan vindt de agent ook stukken met dezelfde betekenis maar andere woorden.
- Je kunt je eigen documenten (PDF, TXT, MD, CSV) in de app slepen. Die worden meteen gebruikt.

## Hoe start ik het?

Je hebt Python 3.11 of nieuwer nodig.

```bash
cd ~/Projects/agent-pipeline-studio
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --port 8020
```

Open http://127.0.0.1:8020. De demo werkt meteen, zonder API-sleutel.

Je kunt ook een voorbeeld starten met een link:
- http://127.0.0.1:8020/#run=ks-2 (een retour boven € 250)
- http://127.0.0.1:8020/#run=fi-3 (een factuur met een gewijzigd rekeningnummer)

De tests draaien:

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

## Een echt AI-model gebruiken

Klik op de knop rechtsboven. Je kunt kiezen uit:

| Keuze | Wat je nodig hebt |
|---|---|
| **OpenAI** | Een API-sleutel van platform.openai.com. Dit is niet hetzelfde als ChatGPT Plus. |
| **Anthropic Claude** | Een API-sleutel van console.anthropic.com. Dit is niet hetzelfde als een claude.ai-abonnement. |
| **Ollama** | Gratis en op je eigen computer. Installeer Ollama en voer `ollama pull llama3.1` uit. |

**Je API-sleutel blijft veilig.** De sleutel gaat alleen mee met je eigen verzoeken. De server slaat hem niet op. De browser vergeet hem als je het tabblad sluit, behalve als je "onthoud" kiest.

## Bestanden

```
app/          de server: de stappen, het zoeken, de regels en de AI-modellen
scenarios/    de drie voorbeelden, elk met documenten, gegevens en regels
static/       de webpagina
tests/        de tests
```

Je kunt een nieuw voorbeeld toevoegen zonder code te schrijven. Je hebt alleen een nieuwe map nodig met documenten, gegevens en een instellingenbestand.

## Beperkingen

Dit is een demo. Gegevens verdwijnen als de server opnieuw start. Er is geen login. De acties worden niet echt uitgevoerd. Een echt bedrijf heeft ook koppelingen met eigen systemen, een database en een login nodig.
