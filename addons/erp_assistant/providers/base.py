from dataclasses import dataclass, field

# Neutral history format passed to every adapter (a list of dicts):
#   {"role": "user", "content": str}
#   {"role": "assistant", "content": str, "tool_calls": [{"id", "name", "arguments"}],
#    "provider": str, "raw": provider-native content or None}
#   {"role": "tool", "tool_call_id": str, "name": str, "content": str, "is_error": bool}
#
# Neutral tool definition: {"name": str, "description": str, "parameters": JSON schema}


class ProviderError(Exception):
    """A provider call failed; the message is safe to show to the user."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: object  # dict when the model sent valid JSON, otherwise None


@dataclass
class ProviderTurn:
    text: str
    tool_calls: list = field(default_factory=list)
    # "end" | "tool_use" | "max_tokens" | "refusal"
    stop: str = "end"
    # Provider-native assistant content, replayed unchanged to the same
    # provider (Claude needs its thinking blocks back as they were sent).
    raw: object = None
    model: str = ""
