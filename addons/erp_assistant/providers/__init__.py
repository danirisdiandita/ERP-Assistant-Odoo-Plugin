"""Adapters between ERP Assistant and AI model providers.

Each adapter takes the conversation in a provider-neutral form and returns
a ``ProviderTurn``. Provider SDKs are imported lazily so the module installs
even when only one SDK is present.
"""
from .base import ProviderError, ProviderTurn, ToolCall

PROVIDERS = [
    ("anthropic", "Claude (Anthropic)"),
    ("openai", "OpenAI"),
    ("openrouter", "OpenRouter"),
]


def get_provider(name, model=None, api_key=None):
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(model=model, api_key=api_key)
    if name in ("openai", "openrouter"):
        from .openai_provider import OpenAIProvider

        return OpenAIProvider(name, model=model, api_key=api_key)
    raise ProviderError(f"Unknown AI provider: {name!r}")
