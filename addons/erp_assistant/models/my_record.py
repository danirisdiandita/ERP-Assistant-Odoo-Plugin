from odoo import api, fields, models
from odoo.exceptions import ValidationError


class MyRecord(models.Model):
    _name = "erp_assistant.record"
    _description = "My Record"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"

    name = fields.Char(required=True, tracking=True)
    description = fields.Text()
    date = fields.Date(default=fields.Date.context_today)
    partner_id = fields.Many2one("res.partner", string="Customer")
    quantity = fields.Integer(default=1)
    unit_price = fields.Float()
    total = fields.Float(compute="_compute_total", store=True)
    state = fields.Selection(
        [("draft", "Draft"), ("confirmed", "Confirmed"), ("done", "Done")],
        default="draft",
        tracking=True,
    )

    _sql_constraints = [
        ("quantity_positive", "CHECK(quantity > 0)", "Quantity must be positive."),
    ]

    @api.depends("quantity", "unit_price")
    def _compute_total(self):
        for rec in self:
            rec.total = rec.quantity * rec.unit_price

    @api.constrains("unit_price")
    def _check_unit_price(self):
        for rec in self:
            if rec.unit_price < 0:
                raise ValidationError("Unit price cannot be negative.")

    def action_confirm(self):
        self.write({"state": "confirmed"})

    def action_done(self):
        self.write({"state": "done"})

    def action_reset_draft(self):
        self.write({"state": "draft"})
