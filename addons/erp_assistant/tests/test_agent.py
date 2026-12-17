import json

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.erp_assistant.providers import ProviderError, ProviderTurn

from .common import fake_provider, text_turn, tool_turn


@tagged("post_install", "-at_install")
class TestAgent(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login="assistant_user", groups="base.group_user")
        cls.env = cls.env(user=cls.user)
        cls.agent = cls.env["erp.assistant.agent"]
        cls.conversation = cls.env["erp.assistant.conversation"].create({})

    def test_get_context_tool(self):
        result, is_error = self.agent._run_tool("get_context", {})
        self.assertFalse(is_error)
        self.assertEqual(json.loads(result)["user"], self.user.name)

    def test_unknown_tool_and_bad_arguments(self):
        self.assertEqual(self.agent._run_tool("nope", {}), ("Unknown tool: nope", True))
        self.assertTrue(self.agent._run_tool("get_context", {"x": 1})[1])
        self.assertTrue(self.agent._run_tool("get_context", None)[1])

    def test_tool_definitions_sorted_without_method(self):
        defs = self.agent._get_tool_definitions()
        self.assertEqual([d["name"] for d in defs], sorted(d["name"] for d in defs))
        self.assertNotIn("method", defs[0])

    def test_tool_loop(self):
        self.conversation.prompt = "What day is it?"
        with fake_provider(self.env, [tool_turn("get_context", {}), text_turn("Today is a fine day.")]) as p:
            self.conversation.action_send()
        roles = self.conversation.message_ids.mapped("role")
        self.assertEqual(roles, ["user", "assistant", "tool", "assistant"])
        self.assertEqual(self.conversation.name, "What day is it?")
        self.assertFalse(self.conversation.prompt)
        # The second call carries the tool result back to the model.
        self.assertEqual(p.calls[1][-1]["role"], "tool")
        self.assertFalse(p.calls[1][-1]["is_error"])
        self.assertIn("Today is a fine day.", self.conversation.transcript_html)

    def test_provider_error_is_shown(self):
        def fail(history):
            raise ProviderError("No key configured")

        self.conversation.prompt = "Hi"
        with fake_provider(self.env, [fail]):
            self.conversation.action_send()
        last = self.conversation.message_ids[-1]
        self.assertEqual((last.role, last.content), ("error", "No key configured"))

    def test_refusal_and_error_messages_not_sent_to_model(self):
        self.conversation.prompt = "Hi"
        with fake_provider(self.env, [ProviderTurn(text="", stop="refusal")]):
            self.conversation.action_send()
        self.conversation.prompt = "Hello again"
        with fake_provider(self.env, [text_turn("Hello!")]) as p:
            self.conversation.action_send()
        self.assertNotIn("error", [m["role"] for m in p.calls[0]])

    def test_step_limit(self):
        self.conversation.prompt = "Loop"
        turns = [tool_turn("get_context", {}, call_id=f"c{i}") for i in range(10)]
        with fake_provider(self.env, turns):
            self.conversation.action_send()
        self.assertEqual(self.conversation.message_ids[-1].role, "error")

    def test_empty_prompt_rejected(self):
        with self.assertRaises(UserError):
            self.conversation.action_send()

    def test_other_users_cannot_read_conversation(self):
        other = new_test_user(self.env(su=True), login="other_user", groups="base.group_user")
        with self.assertRaises(AccessError):
            self.conversation.with_user(other).read(["name"])
        with self.assertRaises(UserError):
            self.conversation.user_id = other
