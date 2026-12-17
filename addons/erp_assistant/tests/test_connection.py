import os
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

KEY = "sk-test-secret-key-123"
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}


@tagged("post_install", "-at_install")
@patch.dict(os.environ, CLEAN_ENV, clear=True)
class TestConnection(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.params = cls.env["ir.config_parameter"].sudo()
        for name in ("provider", "model", "anthropic_api_key", "openai_api_key", "openrouter_api_key"):
            cls.params.set_param(f"erp_assistant.{name}", False)
        cls.admin = cls.env.ref("base.user_admin")
        cls.user = new_test_user(cls.env, login="connection_user", groups="base.group_user")
        cls.as_admin = cls.env["erp.assistant.connection"].with_user(cls.admin)
        cls.as_user = cls.env["erp.assistant.connection"].with_user(cls.user)

    def test_unset_provider_is_not_connected(self):
        status = self.as_user.get_status()
        self.assertEqual(status, {"connected": False, "provider": False, "provider_label": False, "can_configure": False})

    def test_provider_without_key_is_not_connected(self):
        self.params.set_param("erp_assistant.provider", "anthropic")
        self.assertFalse(self.as_user.get_status()["connected"])

    def test_stored_key_connects(self):
        self.params.set_param("erp_assistant.provider", "openrouter")
        self.params.set_param("erp_assistant.openrouter_api_key", KEY)
        status = self.as_user.get_status()
        self.assertTrue(status["connected"])
        self.assertEqual((status["provider"], status["provider_label"]), ("openrouter", "OpenRouter"))
        self.assertNotIn(KEY[:6], repr(status))

    def test_env_var_key_connects(self):
        self.params.set_param("erp_assistant.provider", "openai")
        with patch.dict(os.environ, {"OPENAI_API_KEY": KEY}):
            status = self.as_user.get_status()
        self.assertTrue(status["connected"])
        self.assertNotIn(KEY[:6], repr(status))

    def test_manual_is_connected(self):
        self.params.set_param("erp_assistant.provider", "manual")
        self.assertTrue(self.as_user.get_status()["connected"])

    def test_can_configure_only_for_admin(self):
        self.assertTrue(self.as_admin.get_status()["can_configure"])
        self.assertFalse(self.as_user.get_status()["can_configure"])

    def test_admin_saves_openrouter_key(self):
        status = self.as_admin.save_api_key("openrouter", f"  {KEY}  ", "openai/gpt-5")
        self.assertTrue(status["connected"])
        self.assertEqual(status["provider"], "openrouter")
        self.assertNotIn(KEY[:6], repr(status))
        self.assertEqual(self.params.get_param("erp_assistant.openrouter_api_key"), KEY)
        self.assertEqual(self.params.get_param("erp_assistant.model"), "openai/gpt-5")

    def test_model_required_for_openrouter_and_openai(self):
        for provider in ("openrouter", "openai"):
            with self.subTest(provider=provider), self.assertRaises(UserError):
                self.as_admin.save_api_key(provider, KEY, "  ")
        self.assertFalse(self.as_user.get_status()["connected"])

    def test_anthropic_without_model_clears_model(self):
        self.params.set_param("erp_assistant.model", "old-model")
        status = self.as_admin.save_api_key("anthropic", KEY)
        self.assertTrue(status["connected"])
        self.assertEqual(status["provider"], "anthropic")
        self.assertFalse(self.params.get_param("erp_assistant.model"))

    def test_empty_key_rejected(self):
        for key in ("", "   ", None):
            with self.subTest(key=key), self.assertRaises(UserError):
                self.as_admin.save_api_key("anthropic", key)

    def test_unknown_provider_rejected(self):
        for provider in ("manual", "nope"):
            with self.subTest(provider=provider), self.assertRaises(UserError):
                self.as_admin.save_api_key(provider, KEY, "m")

    def test_non_admin_cannot_save(self):
        with self.assertRaises(AccessError):
            self.as_user.save_api_key("openrouter", KEY, "openai/gpt-5")
        self.assertFalse(self.params.get_param("erp_assistant.openrouter_api_key"))

    def test_settings_report_saved_keys_without_revealing_them(self):
        self.as_admin.save_api_key("openrouter", KEY, "openai/gpt-5")
        with patch.dict(os.environ, {"OPENAI_API_KEY": KEY}):
            settings = self.as_admin.get_settings()
        self.assertEqual(settings, {
            "provider": "openrouter",
            "model": "openai/gpt-5",
            "has_key": {"openrouter": True, "anthropic": False, "openai": True},
        })
        self.assertNotIn(KEY[:6], repr(settings))

    def test_change_model_keeps_saved_key(self):
        self.as_admin.save_api_key("openrouter", KEY, "openai/gpt-5")
        status = self.as_admin.save_api_key("openrouter", "", "anthropic/claude-opus")
        self.assertTrue(status["connected"])
        self.assertEqual(self.params.get_param("erp_assistant.openrouter_api_key"), KEY)
        self.assertEqual(self.params.get_param("erp_assistant.model"), "anthropic/claude-opus")

    def test_switch_back_to_provider_with_saved_key(self):
        self.as_admin.save_api_key("anthropic", KEY)
        self.as_admin.save_api_key("openrouter", "sk-other", "openai/gpt-5")
        status = self.as_admin.save_api_key("anthropic", None, "claude-sonnet-5-5")
        self.assertEqual((status["provider"], status["connected"]), ("anthropic", True))
        self.assertEqual(self.params.get_param("erp_assistant.anthropic_api_key"), KEY)
        self.assertEqual(self.params.get_param("erp_assistant.openrouter_api_key"), "sk-other")

    def test_empty_key_uses_env_var(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": KEY}):
            status = self.as_admin.save_api_key("anthropic", "")
        self.assertEqual(status["provider"], "anthropic")
        self.assertFalse(self.params.get_param("erp_assistant.anthropic_api_key"))

    def test_non_admin_cannot_read_settings(self):
        with self.assertRaises(AccessError):
            self.as_user.get_settings()

    def test_chat_refused_when_not_connected(self):
        Conversation = self.env["erp.assistant.conversation"].with_user(self.user)
        conversations = Conversation.search_count([])
        messages = self.env["erp.assistant.message"].search_count([])
        with self.assertRaises(UserError):
            Conversation.send_chat_message(False, "Hello")
        self.assertEqual(Conversation.search_count([]), conversations)
        self.assertEqual(self.env["erp.assistant.message"].search_count([]), messages)
