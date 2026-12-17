from odoo.tests import BaseCase, tagged

from odoo.addons.erp_assistant.providers.anthropic_provider import to_anthropic_messages
from odoo.addons.erp_assistant.providers.openai_provider import to_openai_messages

HISTORY = [
    {"role": "user", "content": "Invoice PT ABC"},
    {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"id": "t1", "name": "search_partners", "arguments": {"query": "ABC"}},
            {"id": "t2", "name": "get_context", "arguments": {}},
        ],
        "provider": "openai",
        "raw": None,
    },
    {"role": "tool", "tool_call_id": "t1", "name": "search_partners", "content": "[]", "is_error": False},
    {"role": "tool", "tool_call_id": "t2", "name": "get_context", "content": "{}", "is_error": False},
    {"role": "assistant", "content": "", "tool_calls": [], "provider": "anthropic", "raw": []},
]


@tagged("post_install", "-at_install")
class TestProviders(BaseCase):
    def test_anthropic_groups_tool_results_and_skips_empty_turns(self):
        messages = to_anthropic_messages(HISTORY)
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user"])
        self.assertEqual([b["tool_use_id"] for b in messages[2]["content"]], ["t1", "t2"])
        self.assertEqual(messages[1]["content"][0]["type"], "tool_use")

    def test_anthropic_replays_raw_content_unchanged(self):
        raw = [{"type": "thinking", "thinking": "", "signature": "sig"}, {"type": "text", "text": "Hi"}]
        history = [
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hi", "tool_calls": [], "provider": "anthropic", "raw": raw},
        ]
        self.assertIs(to_anthropic_messages(history)[1]["content"], raw)

    def test_openai_format(self):
        messages = to_openai_messages("sys", HISTORY)
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "tool", "tool"])
        self.assertEqual(messages[2]["tool_calls"][0]["function"]["arguments"], '{"query": "ABC"}')
