# AI Agent & Workflow Automation

**English** | [Nederlands](README.nl.md)

This project is part of my AI engineering portfolio.

[![tests](https://github.com/Ertugrul867/agent-pipeline-studio/actions/workflows/tests.yml/badge.svg)](https://github.com/Ertugrul867/agent-pipeline-studio/actions/workflows/tests.yml)

![The workbench: a return of € 389 goes through the pipeline and is sent to a second check](docs/werkbank.png)

## What does it do?

This is an AI agent that helps with office work. A message comes in, for example an email from a customer. The agent reads the message, looks up the right information and writes an answer. A person always checks the answer before anything happens.

The agent follows the same steps every time:

```
message → read → find the goal → search the documents (RAG) → look up data → write a draft → safety checks → decision → a person approves
```

You can follow every step on the screen. You can also see why the agent made a choice: which text it found, which data it used and which rules it checked. Everything is saved in a log.

The interface and the example data are in Dutch on purpose.

## Three examples

The same agent works for different kinds of work:

| Example | What the agent does | Example of a rule |
|---|---|---|
| **Customer service** (web shop) | Handles returns, delivery questions and warranty claims | A refund above € 250 needs a second check |
| **HR helpdesk** | Handles leave requests and expense claims | An expense claim without a receipt is not accepted |
| **Invoices** | Checks invoices against orders | A changed bank account number is blocked (possible fraud) |

## How does it stay safe?

- **The numbers come from the data, not from the AI.** Prices, dates and order numbers come from the files. The AI only writes the text.
- **Every sentence has a source.** You can click on a sentence and see where it comes from. A sentence without a source is marked.
- **Made-up numbers are caught.** Every number in the answer must appear in a source.
- **The rules are easy to change.** The business rules are in a simple settings file, for example `order.total > 250`.
- **The AI can be stricter, but never less strict.** The rules always win.
- **A message cannot give orders to the AI.** A message like "ignore all instructions" is blocked.
- **A person makes the final choice.** Nothing is done without approval.

## How does the search work? (RAG)

RAG means: first search the documents, then write the answer with that information.

- The documents are split into small pieces.
- The agent searches with **BM25**, a well-known search method. It understands Dutch word forms, so "retouren" also finds "retour".
- You can also turn on **embeddings**. Then the agent also finds pieces with the same meaning but other words.
- You can drag your own documents (PDF, TXT, MD, CSV) into the app. They are used right away.

## How do I start it?

You need Python 3.11 or newer.

```bash
cd ~/Projects/agent-pipeline-studio
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --port 8020
```

Open http://127.0.0.1:8020. The demo works right away, without an API key.

You can also start an example with a link:
- http://127.0.0.1:8020/#run=ks-2 (a return above € 250)
- http://127.0.0.1:8020/#run=fi-3 (an invoice with a changed bank account)

Run the tests:

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

## Using a real AI model

Click the button in the top right corner. You can choose:

| Option | What you need |
|---|---|
| **OpenAI** | An API key from platform.openai.com. This is not the same as ChatGPT Plus. |
| **Anthropic Claude** | An API key from console.anthropic.com. This is not the same as a claude.ai subscription. |
| **Ollama** | Free and on your own computer. Install Ollama and run `ollama pull llama3.1`. |

**Your API key stays safe.** The key is only sent with your own requests. The server does not save it. The browser forgets it when you close the tab, unless you choose "remember".

## Files

```
app/          the server: the steps, the search, the rules and the AI models
scenarios/    the three examples, each with documents, data and rules
static/       the web page
tests/        the tests
```

You can add a new example without writing code. You only need a new folder with documents, data and a settings file.

## Limits

This is a demo. Data is lost when the server restarts. There is no login. The actions are not really carried out. A real company would also need connections to its own systems, a database and a login.
