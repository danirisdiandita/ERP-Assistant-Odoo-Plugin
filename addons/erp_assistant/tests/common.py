from contextlib import contextmanager
from unittest.mock import patch

from odoo.addons.erp_assistant.providers import ProviderTurn, ToolCall


class FakeProvider:
    """Replays scripted turns instead of calling an AI provider.

    Each scripted turn is either a ``ProviderTurn`` or a callable taking the
    history and returning one. Every history the agent sends is kept in
    ``self.calls`` for assertions.
    """

    name = "fake"

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []

    def chat(self, system, history, tools):
        self.calls.append(history)
        turn = self.turns.pop(0)
        return turn(history) if callable(turn) else turn


def tool_turn(name, arguments, call_id="call_1"):
    return ProviderTurn(text="", tool_calls=[ToolCall(call_id, name, arguments)], stop="tool_use")


def text_turn(text):
    return ProviderTurn(text=text)


@contextmanager
def fake_provider(env, turns):
    # The chat refuses to run unless a provider is connected; mockup mode counts.
    env["ir.config_parameter"].sudo().set_param("erp_assistant.provider", "manual")
    provider = FakeProvider(turns)
    with patch.object(type(env["erp.assistant.conversation"]), "_get_provider", lambda self: provider):
        yield provider
