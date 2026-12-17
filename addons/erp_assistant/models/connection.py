from odoo import _, api, models
from odoo.exceptions import AccessError, UserError

from ..providers import PROVIDERS, resolve_api_key

# Providers an admin can connect with an API key, and whether each needs a model ID.
MODEL_REQUIRED = {"openrouter": True, "anthropic": False, "openai": True}


class ErpAssistantConnection(models.AbstractModel):
    """Whether an AI provider is connected, and connecting one with an API key.

    The status sent to the browser never contains an API key or any part of one.
    """

    _name = "erp.assistant.connection"
    _description = "ERP Assistant AI Connection"

    @api.model
    def get_status(self):
        # Every chat user needs the status, but provider settings are system
        # parameters only admins may read. Only the provider name leaves this method.
        params = self.env["ir.config_parameter"].sudo()
        provider = params.get_param("erp_assistant.provider") or False
        connected = provider == "manual" or bool(
            resolve_api_key(provider, params.get_param(f"erp_assistant.{provider}_api_key"))
        )
        return {
            "connected": connected,
            "provider": provider,
            "provider_label": dict(PROVIDERS).get(provider, False),
            "can_configure": self.env.is_system(),
        }

    @api.model
    def save_api_key(self, provider, api_key, model=False):
        if not self.env.is_system():
            raise AccessError(_("Only administrators can connect an AI provider."))
        if provider not in MODEL_REQUIRED:
            raise UserError(_("Unknown AI provider: %s", provider))
        api_key = (api_key or "").strip()
        model = (model or "").strip()
        if not api_key:
            raise UserError(_("Enter an API key."))
        if MODEL_REQUIRED[provider] and not model:
            raise UserError(_("Enter a model ID."))
        params = self.env["ir.config_parameter"].sudo()
        params.set_param("erp_assistant.provider", provider)
        params.set_param(f"erp_assistant.{provider}_api_key", api_key)
        # An empty model is removed, so the Claude adapter uses its default model.
        params.set_param("erp_assistant.model", model or False)
        return self.get_status()
