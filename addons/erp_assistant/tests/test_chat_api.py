from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from .common import fake_provider, text_turn, tool_turn


@tagged("post_install", "-at_install")
class TestChatApi(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].set_param("erp_assistant.provider", "manual")
        cls.user = new_test_user(cls.env, login="chat_user", groups="base.group_user")
        cls.other = new_test_user(cls.env, login="chat_other", groups="base.group_user")
        cls.env = cls.env(user=cls.user)
        cls.Conversation = cls.env["erp.assistant.conversation"]

    def test_send_without_id_creates_named_session(self):
        text = "  Create an invoice for Azure Interior with a name longer than sixty characters  "
        result = self.Conversation.send_chat_message(False, text)
        self.assertEqual(result["session"]["name"], text.strip()[:60])
        self.assertEqual([m["role"] for m in result["messages"]], ["user", "assistant"])
        self.assertEqual(result["messages"][0]["content"], text.strip())
        self.assertIn("mockup", result["messages"][1]["content"].lower())
        self.assertEqual(self.Conversation.browse(result["session"]["id"]).user_id, self.user)

    def test_second_send_appends_and_keeps_name(self):
        first = self.Conversation.send_chat_message(None, "Hello")
        second = self.Conversation.send_chat_message(first["session"]["id"], "Find customer Deco Addict")
        self.assertEqual(second["session"], first["session"])
        self.assertEqual([m["role"] for m in second["messages"]], ["user", "assistant"] * 2)
        self.assertEqual(second["messages"][2]["content"], "Find customer Deco Addict")

    def test_sessions_most_recent_first_and_own_only(self):
        older = self.Conversation.create({"name": "Older"})
        newer = self.Conversation.create({"name": "Newer"})
        self.Conversation.with_user(self.other).create({"name": "Not mine"})
        self.env.cr.execute(
            "UPDATE erp_assistant_conversation SET write_date = now() - interval '1 hour' WHERE id = %s",
            [older.id],
        )
        self.env.invalidate_all()
        self.assertEqual(
            self.Conversation.get_chat_sessions(),
            [{"id": newer.id, "name": "Newer"}, {"id": older.id, "name": "Older"}],
        )

    def test_messages_omit_tool_rows_and_empty_assistant_turns(self):
        with fake_provider(self.env, [tool_turn("get_context", {}), text_turn("Done.")]):
            result = self.Conversation.send_chat_message(False, "What day is it?")
        conversation = self.Conversation.browse(result["session"]["id"])
        self.assertEqual(conversation.message_ids.mapped("role"), ["user", "assistant", "tool", "assistant"])
        messages = conversation.get_chat_messages()
        self.assertEqual(messages, result["messages"])
        self.assertEqual([(m["role"], m["content"]) for m in messages], [("user", "What day is it?"), ("assistant", "Done.")])

    def test_empty_text_rejected(self):
        for text in ("", "   ", None):
            with self.subTest(text=text), self.assertRaises(UserError):
                self.Conversation.send_chat_message(False, text)

    def test_cannot_send_to_another_users_session(self):
        foreign = self.Conversation.with_user(self.other).create({})
        with self.assertRaises(AccessError):
            self.Conversation.send_chat_message(foreign.id, "Hi")
