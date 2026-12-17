"""Adapters between ERP Assistant and AI model providers.

Each adapter takes the conversation in a provider-neutral form and returns
a ``ProviderTurn``. Provider SDKs are imported lazily so the module installs
even when only one SDK is present.
"""
from .base import ProviderError, ProviderTurn, ToolCall

PROVIDERS = [
    ("manual", "Mockup replies (no AI)"),
    ("anthropic", "Claude (Anthropic)"),
    ("openai", "OpenAI"),
    ("openrouter", "OpenRouter"),
]
DEFAULT_PROVIDER = "manual"


def _manual(model, api_key):
    from .manual_provider import ManualProvider

    return ManualProvider()


def _anthropic(model, api_key):
    from .anthropic_provider import AnthropicProvider

    return AnthropicProvider(model=model, api_key=api_key)


def _openai_compatible(name):
    def factory(model, api_key):
        from .openai_provider import OpenAIProvider

        return OpenAIProvider(name, model=model, api_key=api_key)

    return factory


FACTORIES = {
    "manual": _manual,
    "anthropic": _anthropic,
    "openai": _openai_compatible("openai"),
    "openrouter": _openai_compatible("openrouter"),
}


def get_provider(name, model=None, api_key=None):
    factory = FACTORIES.get(name)
    if not factory:
        raise ProviderError(f"Unknown AI provider: {name!r}")
    return factory(model, api_key)
