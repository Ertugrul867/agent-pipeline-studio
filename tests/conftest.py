import pytest

from app.providers import Provider
from app.scenarios import load_all


@pytest.fixture(scope='session')
def scenarios():
    return load_all()


class FakeLLM(Provider):
    """Stands in for a real model: returns a fixed classification and a configurable draft."""

    def __init__(self, intent: str, draft: dict):
        super().__init__('openai', 'nep-model', '')
        self.intent, self.draft, self.calls = intent, draft, []

    def generate(self, system, payload, schema, name, effort='medium'):
        self.calls.append(name)
        if name == 'intent':
            return {'intent': self.intent, 'confidence': 0.93, 'reason': 'test'}
        return self.draft


@pytest.fixture
def fake_llm():
    return FakeLLM
