"""Model-agnostic provider layer. Every provider returns JSON that matches a schema;
the pipeline never depends on one vendor. Keys are passed per request and never stored."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

import httpx


class ProviderError(RuntimeError):
    """Error with a message that is safe to show to the user."""


DEFAULT_MODELS = {
    'openai': {'model': 'gpt-4.1-mini', 'embed': 'text-embedding-3-small'},
    'anthropic': {'model': 'claude-opus-5-5', 'embed': ''},
    'ollama': {'model': 'llama3.1', 'embed': 'nomic-embed-text'},
}
LABELS = {'demo': 'Demo (geen taalmodel)', 'openai': 'OpenAI', 'anthropic': 'Anthropic Claude', 'ollama': 'Ollama (lokaal)'}

# Claude models that take output_config.effort, and those that support server-side refusal fallbacks.
_EFFORT_PREFIXES = ('claude-opus-5', 'claude-sonnet-5', 'claude-fable-5', 'claude-mythos-5', 'claude-haiku-5',
                    'claude-opus-4-8', 'claude-opus-4-7', 'claude-opus-4-6', 'claude-sonnet-4-6')
_FALLBACK_MODELS = ('claude-fable-5-2', 'claude-fable-5-1', 'claude-opus-5-5', 'claude-opus-5', 'claude-sonnet-5-5')


@dataclass
class Provider:
    name: str = 'demo'
    model: str = ''
    embed_model: str = ''

    @property
    def is_demo(self) -> bool:
        return self.name == 'demo'

    @property
    def label(self) -> str:
        return LABELS[self.name] + (f' · {self.model}' if self.model else '')

    @property
    def embedder(self):
        return self if self.embed_model else None

    @property
    def cache_key(self) -> str:
        return f'{self.name}:{self.embed_model}'

    def generate(self, system: str, payload: dict, schema: dict, name: str, effort: str = 'medium') -> dict:
        raise ProviderError('De demomodus gebruikt geen taalmodel.')

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise ProviderError('Deze provider biedt geen embeddings.')


class OpenAIProvider(Provider):
    def __init__(self, key: str, model: str, embed_model: str):
        super().__init__('openai', model, embed_model)
        from openai import OpenAI
        self.client = OpenAI(api_key=key, timeout=60, max_retries=1)

    def generate(self, system, payload, schema, name, effort='medium'):
        import openai
        try:
            r = self.client.responses.create(
                model=self.model, instructions=system, store=False, max_output_tokens=4000,
                input=json.dumps(payload, ensure_ascii=False),
                text={'format': {'type': 'json_schema', 'name': name, 'schema': schema, 'strict': True}})
            return json.loads(r.output_text)
        except openai.AuthenticationError as e:
            raise ProviderError('OpenAI weigert de API-sleutel.') from e
        except openai.RateLimitError as e:
            raise ProviderError('OpenAI: limiet of tegoed bereikt.') from e
        except openai.APIConnectionError as e:
            raise ProviderError('Geen verbinding met OpenAI.') from e
        except openai.APIStatusError as e:
            raise ProviderError(f'OpenAI-fout ({e.status_code}): controleer het model "{self.model}".') from e
        except json.JSONDecodeError as e:
            raise ProviderError('OpenAI gaf geen geldige JSON terug.') from e

    def embed(self, texts):
        import openai
        try:
            r = self.client.embeddings.create(model=self.embed_model, input=texts)
        except openai.APIError as e:
            raise ProviderError(f'Embeddings mislukt bij OpenAI ({self.embed_model}).') from e
        return [d.embedding for d in sorted(r.data, key=lambda d: d.index)]


class AnthropicProvider(Provider):
    """Claude via the Messages API with structured outputs (output_config.format).
    Anthropic has no embeddings endpoint, so retrieval falls back to BM25 with this provider."""

    def __init__(self, key: str, model: str):
        super().__init__('anthropic', model, '')
        import anthropic
        self.client = anthropic.Anthropic(api_key=key, timeout=120, max_retries=1)

    def generate(self, system, payload, schema, name, effort='medium'):
        import anthropic
        output_config = {'format': {'type': 'json_schema', 'schema': schema}}
        if self.model.startswith(_EFFORT_PREFIXES):
            output_config['effort'] = effort
        kwargs = dict(model=self.model, max_tokens=16000, system=system, output_config=output_config,
                      messages=[{'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}])
        try:
            if self.model in _FALLBACK_MODELS:
                # Server-side fallback: if a safety classifier declines, the API retries on a fallback model.
                r = self.client.beta.messages.create(**kwargs, betas=['server-side-fallback-2026-07-01'], fallbacks='default')
            else:
                r = self.client.messages.create(**kwargs)
        except anthropic.AuthenticationError as e:
            raise ProviderError('Anthropic weigert de API-sleutel.') from e
        except anthropic.PermissionDeniedError as e:
            raise ProviderError('Deze sleutel heeft geen toegang tot dit model.') from e
        except anthropic.NotFoundError as e:
            raise ProviderError(f'Model "{self.model}" niet gevonden bij Anthropic.') from e
        except anthropic.RateLimitError as e:
            raise ProviderError('Anthropic: limiet of tegoed bereikt.') from e
        except anthropic.APIConnectionError as e:
            raise ProviderError('Geen verbinding met Anthropic.') from e
        except anthropic.APIStatusError as e:
            raise ProviderError(f'Anthropic-fout ({e.status_code}).') from e
        if r.stop_reason == 'refusal':
            raise ProviderError('Claude heeft dit verzoek geweigerd.')
        if r.stop_reason == 'max_tokens':
            raise ProviderError('Antwoord van Claude is afgekapt (max_tokens).')
        text = next((b.text for b in r.content if b.type == 'text'), '')
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise ProviderError('Claude gaf geen geldige JSON terug.') from e


class OllamaProvider(Provider):
    """Local models via Ollama: data never leaves the machine. URL comes from server config only."""

    def __init__(self, model: str, embed_model: str):
        super().__init__('ollama', model, embed_model)
        self.base = os.getenv('OLLAMA_URL', 'http://127.0.0.1:11434').rstrip('/')

    def _post(self, path, body, timeout=180):
        try:
            r = httpx.post(self.base + path, json=body, timeout=timeout)
        except httpx.HTTPError as e:
            raise ProviderError(f'Ollama niet bereikbaar op {self.base}. Draait "ollama serve"?') from e
        if r.status_code == 404:
            raise ProviderError(f'Model niet gevonden in Ollama. Voer "ollama pull {body.get("model")}" uit.')
        if r.status_code >= 400:
            raise ProviderError(f'Ollama-fout ({r.status_code}).')
        return r.json()

    def generate(self, system, payload, schema, name, effort='medium'):
        data = self._post('/api/chat', {
            'model': self.model, 'stream': False, 'format': schema, 'options': {'temperature': 0},
            'messages': [{'role': 'system', 'content': system},
                         {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}]})
        try:
            return json.loads(data['message']['content'])
        except (KeyError, json.JSONDecodeError) as e:
            raise ProviderError('Ollama gaf geen geldige JSON terug.') from e

    def embed(self, texts):
        data = self._post('/api/embed', {'model': self.embed_model, 'input': texts})
        if 'embeddings' not in data:
            raise ProviderError('Ongeldig antwoord van Ollama-embeddings.')
        return data['embeddings']


def server_key(provider: str) -> str:
    """Keys from .env are only used when ALLOW_SERVER_KEYS=1 (local use). On a public deployment,
    leave it off so visitors must bring their own key."""
    if os.getenv('ALLOW_SERVER_KEYS', '0') != '1':
        return ''
    return os.getenv({'openai': 'OPENAI_API_KEY', 'anthropic': 'ANTHROPIC_API_KEY'}.get(provider, ''), '')


def make_provider(name: str = 'demo', key: str = '', model: str = '', embed_model: str | None = None) -> Provider:
    name = (name or 'demo').lower()
    if name == 'demo':
        return Provider()
    if name not in DEFAULT_MODELS:
        raise ProviderError(f'Onbekende provider "{name}".')
    defaults = DEFAULT_MODELS[name]
    model = (model or defaults['model']).strip()
    embed_model = defaults['embed'] if embed_model is None else embed_model.strip()
    if len(model) > 100 or len(embed_model) > 100:
        raise ProviderError('Modelnaam is te lang.')
    if name == 'ollama':
        return OllamaProvider(model, embed_model)
    key = (key or server_key(name)).strip()
    if not key:
        raise ProviderError(f'Geen API-sleutel voor {LABELS[name]}. Vul hem in bij Instellingen.')
    if len(key) > 512:
        raise ProviderError('API-sleutel is te lang.')
    if name == 'openai':
        return OpenAIProvider(key, model, embed_model)
    return AnthropicProvider(key, model)
