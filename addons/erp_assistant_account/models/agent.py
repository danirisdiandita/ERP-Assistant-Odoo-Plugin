from odoo import Command, api, fields, models
from odoo.exceptions import UserError

MAX_RESULTS = 20


class ErpAssistantAgent(models.AbstractModel):
    _inherit = "erp.assistant.agent"

    @api.model
    def _get_tools(self):
        return super()._get_tools() + [
            {
                "name": "search_partners",
                "description": (
                    "Search customers/contacts by name, email or tax ID. "
                    "Returns up to `limit` matches with their IDs."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Part of the name, email or tax ID"},
                        "limit": {"type": "integer", "description": f"Max results, 1-{MAX_RESULTS}. Default 10."},
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
                "method": "_tool_search_partners",
                "access": ("account", "read"),
            },
            {
                "name": "create_partner",
                "description": (
                    "Create a new customer. Only use after search_partners found no match "
                    "and the user confirmed the details."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "email": {"type": "string"},
                        "phone": {"type": "string"},
                        "is_company": {"type": "boolean", "description": "True for a company. Default true."},
                    },
                    "required": ["name"],
                    "additionalProperties": False,
                },
                "method": "_tool_create_partner",
                "access": ("account", "draft"),
            },
            {
                "name": "search_products",
                "description": "Search sellable products by name or internal reference. Returns IDs and sale prices.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Part of the product name or reference"},
                        "limit": {"type": "integer", "description": f"Max results, 1-{MAX_RESULTS}. Default 10."},
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
                "method": "_tool_search_products",
                "access": ("account", "read"),
            },
            {
                "name": "create_invoice",
                "description": (
                    "Create a DRAFT customer invoice. Each line needs a product_id (from "
                    "search_products) or a description with a price_unit. Without price_unit "
                    "the product's sale price is used. Taxes come from the product."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "partner_id": {"type": "integer", "description": "Customer ID from search_partners"},
                        "lines": {
                            "type": "array",
                            "minItems": 1,
                            "items": {
                                "type": "object",
                                "properties": {
                                    "product_id": {"type": "integer"},
                                    "description": {"type": "string"},
                                    "quantity": {"type": "number", "description": "Default 1"},
                                    "price_unit": {"type": "number"},
                                },
                                "additionalProperties": False,
                            },
                        },
                        "invoice_date": {"type": "string", "description": "YYYY-MM-DD. Leave out to set it on confirmation."},
                        "reference": {"type": "string", "description": "Customer reference, e.g. a PO number"},
                    },
                    "required": ["partner_id", "lines"],
                    "additionalProperties": False,
                },
                "method": "_tool_create_invoice",
                "access": ("account", "draft"),
            },
        ]

    # ------------------------------------------------------------------ tools

    @api.model
    def _clamp_limit(self, limit):
        return max(1, min(int(limit), MAX_RESULTS))

    @api.model
    def _tool_search_partners(self, query, limit=10):
        partners = self.env["res.partner"].search(
            ["|", "|", ("name", "ilike", query), ("email", "ilike", query), ("vat", "ilike", query)],
            limit=self._clamp_limit(limit),
        )
        return [
            {
                "id": p.id,
                "name": p.display_name,
                "email": p.email or None,
                "vat": p.vat or None,
                "is_company": p.is_company,
            }
            for p in partners
        ]

    @api.model
    def _tool_create_partner(self, name, email=None, phone=None, is_company=True):
        partner = self.env["res.partner"].create({
            "name": name,
            "email": email or False,
            "phone": phone or False,
            "is_company": bool(is_company),
        })
        return {"id": partner.id, "name": partner.display_name}

    @api.model
    def _tool_search_products(self, query, limit=10):
        products = self.env["product.product"].search(
            [("sale_ok", "=", True), "|", ("name", "ilike", query), ("default_code", "ilike", query)],
            limit=self._clamp_limit(limit),
        )
        return [
            {
                "id": p.id,
                "name": p.display_name,
                "reference": p.default_code or None,
                "sale_price": p.lst_price,
                "unit": p.uom_id.name,
            }
            for p in products
        ]

    @api.model
    def _tool_create_invoice(self, partner_id, lines, invoice_date=None, reference=None):
        partner = self.env["res.partner"].browse(int(partner_id)).exists()
        if not partner:
            raise UserError(f"No customer with ID {partner_id}. Use search_partners first.")
        if not lines:
            raise UserError("An invoice needs at least one line.")
        line_commands = []
        for index, line in enumerate(lines, start=1):
            vals = {"quantity": float(line.get("quantity") or 1)}
            if line.get("product_id"):
                product = self.env["product.product"].browse(int(line["product_id"])).exists()
                if not product:
                    raise UserError(f"Line {index}: no product with ID {line['product_id']}.")
                vals["product_id"] = product.id
            elif not line.get("description"):
                raise UserError(f"Line {index}: give a product_id or a description.")
            elif line.get("price_unit") is None:
                raise UserError(f"Line {index}: a line without a product needs a price_unit.")
            if line.get("description"):
                vals["name"] = line["description"]
            if line.get("price_unit") is not None:
                vals["price_unit"] = float(line["price_unit"])
            line_commands.append(Command.create(vals))

        move = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": partner.id,
            "invoice_date": fields.Date.to_date(invoice_date) if invoice_date else False,
            "ref": reference or False,
            "invoice_line_ids": line_commands,
        })
        return {
            "id": move.id,
            "state": move.state,
            "customer": partner.display_name,
            "currency": move.currency_id.name,
            "amount_untaxed": move.amount_untaxed,
            "amount_tax": move.amount_tax,
            "amount_total": move.amount_total,
            "lines": [
                {"description": l.name, "quantity": l.quantity, "price_unit": l.price_unit, "subtotal": l.price_subtotal}
                for l in move.invoice_line_ids
            ],
            "url": f"/web#id={move.id}&model=account.move&view_type=form",
        }
