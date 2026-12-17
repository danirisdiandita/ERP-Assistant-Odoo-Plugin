from odoo import fields, models

from ..providers import DEFAULT_PROVIDER, PROVIDERS


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    erp_assistant_provider = fields.Selection(
        PROVIDERS,
        string="AI Provider",
        default=DEFAULT_PROVIDER,
        config_parameter="erp_assistant.provider",
        help="Mockup replies answer with fixed sample text and need no API key.",
    )
    erp_assistant_model = fields.Char(
        string="AI Model",
        config_parameter="erp_assistant.model",
        help="Model ID. Leave empty with Claude to use claude-opus-5-5. "
        "Required for OpenAI and OpenRouter (see openrouter.ai/models).",
    )
    erp_assistant_anthropic_api_key = fields.Char(
        string="Anthropic API Key", config_parameter="erp_assistant.anthropic_api_key"
    )
    erp_assistant_openai_api_key = fields.Char(
        string="OpenAI API Key", config_parameter="erp_assistant.openai_api_key"
    )
    erp_assistant_openrouter_api_key = fields.Char(
        string="OpenRouter API Key", config_parameter="erp_assistant.openrouter_api_key"
    )
