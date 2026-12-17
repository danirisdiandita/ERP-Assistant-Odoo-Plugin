from odoo import fields, models


class ErpAssistantMessage(models.Model):
    _name = "erp.assistant.message"
    _description = "ERP Assistant Message"
    _order = "id"

    conversation_id = fields.Many2one(
        "erp.assistant.conversation", required=True, ondelete="cascade", index=True
    )
    role = fields.Selection(
        [
            ("user", "User"),
            ("assistant", "Assistant"),
            ("tool", "Tool result"),
            ("error", "Error"),  # shown to the user, never sent to the model
            ("action", "Approval"),  # outcome of a proposed change; content is the note for the model
        ],
        required=True,
    )
    content = fields.Text()
    tool_calls = fields.Json(help="Tool calls requested by the assistant: [{id, name, arguments}]")
    tool_call_id = fields.Char()
    tool_name = fields.Char()
    is_error = fields.Boolean()
    provider = fields.Char()
    model = fields.Char()
    action_id = fields.Many2one("erp.assistant.action", ondelete="cascade")
    raw = fields.Json(help="Provider-native assistant content, replayed unchanged to the same provider.")
