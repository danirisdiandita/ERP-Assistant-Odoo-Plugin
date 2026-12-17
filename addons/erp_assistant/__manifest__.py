{
    "name": "ERP Assistant",
    "version": "17.0.1.0.0",
    "summary": "AI chat assistant that works inside Odoo",
    "description": """
Chat with an AI assistant that acts in Odoo through tools.
Supports Claude (Anthropic), OpenAI and OpenRouter. Skill modules such as
erp_assistant_account add tools; this module holds the chat, the provider
connection and the tool registry.
""",
    "category": "Productivity",
    "author": "Wicara",
    "license": "LGPL-3",
    "depends": ["base", "base_setup"],
    "data": [
        "security/erp_assistant_security.xml",
        "security/ir.model.access.csv",
        "views/conversation_views.xml",
        "views/res_config_settings_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": True,
}
