from contextlib import contextmanager
from unittest.mock import patch

from odoo.addons.erp_assistant.models.action import CONVERSATION_KEY
from odoo.addons.erp_assistant.providers import ProviderTurn, ToolCall

WRITE_TOOLS = frozenset({
    "create_record", "update_record", "delete_record", "run_action", "undo_change", "create_partner", "create_invoice",
})


class FakeProvider:
    """Replays scripted turns instead of calling an AI provider.

    Each scripted turn is either a ``ProviderTurn`` or a callable taking the
    history and returning one. Its text is streamed in two pieces. Every
    history the agent sends is kept in ``self.calls`` for assertions.
    """

    name = "fake"

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []

    def stream(self, system, history, tools):
        self.calls.append(history)
        turn = self.turns.pop(0)
        turn = turn(history) if callable(turn) else turn
        half = len(turn.text) // 2
        for piece in (turn.text[:half], turn.text[half:]):
            if piece:
                yield piece
        return turn


def tool_turn(name, arguments, call_id="call_1"):
    return ProviderTurn(text="", tool_calls=[ToolCall(call_id, name, arguments)], stop="tool_use")


def text_turn(text):
    return ProviderTurn(text=text)


@contextmanager
def fake_provider(env, turns):
    # The chat refuses to run unless a provider is connected; mockup mode counts.
    env["ir.config_parameter"].sudo().set_param("erp_assistant.provider", "manual")
    env["ir.config_parameter"].sudo().set_param("erp_assistant.audience", False)
    provider = FakeProvider(turns)
    with patch.object(type(env["erp.assistant.conversation"]), "_get_provider", lambda self: provider):
        yield provider


def chat_agent(env):
    """The agent as it runs inside a new chat of ``env.user``, where write tools can propose."""
    conversation = env["erp.assistant.conversation"].create({})
    return env["erp.assistant.agent"].with_context(**{CONVERSATION_KEY: conversation.id})


def run_tool(agent, name, arguments):
    """``agent._run_tool``, adding a summary to write tools that lack one."""
    if name in WRITE_TOOLS:
        arguments = {"summary": "Test change", **arguments}
    return agent._run_tool(name, arguments)
