import json
import os

from .base import ProviderError, ProviderTurn, ToolCall

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
TIMEOUT_SECONDS = 120

ENV_KEYS = {"openai": "OPENAI_API_KEY", "openrouter": "OPENROUTER_API_KEY"}
LABELS = {"openai": "OpenAI", "openrouter": "OpenRouter"}


def to_openai_messages(system, history):
    """Convert the neutral history into Chat Completions ``messages``."""
    messages = [{"role": "system", "content": system}]
    for item in history:
        role = item["role"]
        if role == "user":
            messages.append({"role": "user", "content": item["content"]})
        elif role == "assistant":
            calls = item.get("tool_calls") or []
            if not item.get("content") and not calls:
                continue
            msg = {"role": "assistant", "content": item.get("content") or None}
            if calls:
                msg["tool_calls"] = [
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {"name": c["name"], "arguments": json.dumps(c["arguments"] or {})},
                    }
                    for c in calls
                ]
            messages.append(msg)
        elif role == "tool":
            messages.append({"role": "tool", "tool_call_id": item["tool_call_id"], "content": item["content"]})
    return messages


class OpenAIProvider:
    """OpenAI, and OpenRouter through its OpenAI-compatible endpoint."""

    def __init__(self, name, model=None, api_key=None):
        try:
            import openai
        except ImportError as e:
            raise ProviderError("The 'openai' Python package is not installed on the Odoo server.") from e
        self._openai = openai
        self.name = name
        self.label = LABELS[name]
        if not model:
            raise ProviderError(f"Set the {self.label} model name in Settings > ERP Assistant.")
        self.model = model
        api_key = api_key or os.environ.get(ENV_KEYS[name])
        if not api_key:
            raise ProviderError(f"No {self.label} API key. Set it in Settings > ERP Assistant.")
        kwargs = {"api_key": api_key, "timeout": TIMEOUT_SECONDS, "max_retries": 2}
        if name == "openrouter":
            kwargs["base_url"] = OPENROUTER_BASE_URL
        self.client = openai.OpenAI(**kwargs)

    def chat(self, system, history, tools):
        openai = self._openai
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=to_openai_messages(system, history),
                tools=[
                    {
                        "type": "function",
                        "function": {
                            "name": t["name"],
                            "description": t["description"],
                            "parameters": t["parameters"],
                        },
                    }
                    for t in tools
                ],
            )
        except openai.AuthenticationError as e:
            raise ProviderError(f"{self.label} rejected the API key.") from e
        except openai.NotFoundError as e:
            raise ProviderError(f"{self.label} does not know the model {self.model!r}.") from e
        except openai.RateLimitError as e:
            raise ProviderError(f"{self.label} rate limit reached. Try again in a minute.") from e
        except openai.BadRequestError as e:
            raise ProviderError(f"{self.label} rejected the request: {e.message}") from e
        except openai.APIStatusError as e:
            raise ProviderError(f"{self.label} API error ({e.status_code}): {e.message}") from e
        except openai.APIConnectionError as e:
            raise ProviderError(f"Could not reach the {self.label} API.") from e

        if not response.choices:
            raise ProviderError(f"{self.label} returned an empty response.")
        choice = response.choices[0]
        message = choice.message
        calls = []
        for tc in message.tool_calls or []:
            try:
                arguments = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                arguments = None  # reported back to the model as a tool error
            calls.append(ToolCall(tc.id, tc.function.name, arguments))
        if calls:
            stop = "tool_use"
        else:
            stop = {"length": "max_tokens", "content_filter": "refusal"}.get(choice.finish_reason, "end")
        return ProviderTurn(
            text=(message.content or "").strip(), tool_calls=calls, stop=stop, model=response.model or self.model
        )
