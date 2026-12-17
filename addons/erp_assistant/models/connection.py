import json

from odoo import _, api, models
from odoo.exceptions import AccessError, UserError

from ..providers import PROVIDERS, resolve_api_key

# Providers an admin can connect with an API key, and whether each needs a model ID.
MODEL_REQUIRED = {"openrouter": True, "anthropic": False, "openai": True}
AUDIENCE_PARAM = "erp_assistant.audience"
# Who may chat with the connected AI. "Only me" is "members" with one user.
AUDIENCE_MODES = ("everyone", "members")
EVERYONE = {"mode": "everyone", "user_ids": []}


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
            "can_use": connected and self._may_use(),
            "provider": provider,
            "provider_label": dict(PROVIDERS).get(provider, False),
            "can_configure": self.env.is_system(),
        }

    def _audience(self):
        # Unset means everyone, as before the setting existed.
        try:
            audience = json.loads(self.env["ir.config_parameter"].sudo().get_param(AUDIENCE_PARAM) or "null")
        except ValueError:
            audience = None
        if not isinstance(audience, dict) or audience.get("mode") not in AUDIENCE_MODES:
            return dict(EVERYONE)
        user_ids = audience.get("user_ids")
        return {"mode": audience["mode"], "user_ids": [i for i in user_ids if isinstance(i, int)]
                if isinstance(user_ids, list) else []}

    def _may_use(self):
        audience = self._audience()
        return audience["mode"] == "everyone" or self.env.uid in audience["user_ids"]

    @api.model
    def get_settings(self):
        """Current provider and model for the AI settings dialog.

        ``has_key`` says per provider whether a key is stored or set in the
        server environment, so the dialog can offer to keep it. Never the key itself.
        """
        self._check_admin()
        params = self.env["ir.config_parameter"].sudo()
        return {
            "provider": params.get_param("erp_assistant.provider") or False,
            "model": params.get_param("erp_assistant.model") or "",
            "audience": self._audience(),
            "has_key": {
                provider: bool(resolve_api_key(provider, params.get_param(f"erp_assistant.{provider}_api_key")))
                for provider in MODEL_REQUIRED
            },
        }

    @api.model
    def save_api_key(self, provider, api_key, model=False, audience=None):
        """Connect ``provider``. An empty ``api_key`` keeps the key already stored or set in the environment.

        ``audience`` (``{"mode", "user_ids"}``, see ``AUDIENCE_MODES``) says who may chat
        with it; omitted, it is left as it is.
        """
        self._check_admin()
        audience = self._clean_audience(audience) if audience is not None else None
        if provider not in MODEL_REQUIRED:
            raise UserError(_("Unknown AI provider: %s", provider))
        api_key = (api_key or "").strip()
        model = (model or "").strip()
        params = self.env["ir.config_parameter"].sudo()
        if not api_key and not resolve_api_key(provider, params.get_param(f"erp_assistant.{provider}_api_key")):
            raise UserError(_("Enter an API key."))
        if MODEL_REQUIRED[provider] and not model:
            raise UserError(_("Enter a model ID."))
        params.set_param("erp_assistant.provider", provider)
        if api_key:
            params.set_param(f"erp_assistant.{provider}_api_key", api_key)
        # An empty model is removed, so the Claude adapter uses its default model.
        params.set_param("erp_assistant.model", model or False)
        if audience is not None:
            params.set_param(AUDIENCE_PARAM, json.dumps(audience))
        return self.get_status()

    def _clean_audience(self, audience):
        mode = audience.get("mode") if isinstance(audience, dict) else None
        if mode not in AUDIENCE_MODES:
            raise UserError(_("Choose who can use the AI."))
        if mode == "everyone":
            return dict(EVERYONE)
        ids = audience.get("user_ids")
        ids = [i for i in ids if isinstance(i, int)] if isinstance(ids, list) else []
        users = self.env["res.users"].search([("id", "in", ids), ("share", "=", False)])
        if not users:
            raise UserError(_("Choose at least one person who can use the AI."))
        return {"mode": "members", "user_ids": sorted(users.ids)}

    def _check_admin(self):
        if not self.env.is_system():
            raise AccessError(_("Only administrators can change the AI provider."))
