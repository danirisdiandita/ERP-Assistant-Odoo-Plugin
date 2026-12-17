import json
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are ERP Assistant, an AI assistant working inside the user's Odoo ERP.
You act through the tools provided. Every tool runs with the current user's
access rights, so if a tool reports an access error, the user lacks that right.

- Look records up before using their IDs. Never invent IDs.
- If several records match (for example two customers with similar names) or
  required information is missing, ask one short question instead of guessing.
- Invoices you create stay in Draft. Say they are drafts the user can review
  and confirm; never say an invoice was posted, confirmed or sent.
- Call get_context when you need today's date, the company or its currency.
- When a tool returns an error, explain it plainly and suggest what to do.
- Reply briefly, in the user's language, as plain text: no Markdown formatting
  (no **, no # headings, no tables, no Markdown links). When listing things, use
  simple "-" lists. Give links from tool results as plain URLs on their own.
"""


class ErpAssistantAgent(models.AbstractModel):
    """Registry and runner for the tools the assistant can call.

    Skill modules add tools by inheriting this model, extending
    ``_get_tools`` with ``super()`` and implementing a ``_tool_<name>`` method.
    """

    _name = "erp.assistant.agent"
    _description = "ERP Assistant Agent"

    @api.model
    def _get_system_prompt(self):
        # Keep this free of per-request values (dates, IDs) so providers can cache it.
        return SYSTEM_PROMPT

    @api.model
    def _get_tools(self):
        """Return the tool specs: name, description, parameters (JSON schema), method."""
        return [
            {
                "name": "get_context",
                "description": (
                    "Get the current user, company, company currency, today's date "
                    "and the user's language."
                ),
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
                "method": "_tool_get_context",
            },
        ]

    @api.model
    def _get_tool_definitions(self):
        """Tool specs for the provider, in a stable order (keeps prompt caching effective)."""
        return [
            {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}
            for t in sorted(self._get_tools(), key=lambda t: t["name"])
        ]

    @api.model
    def _run_tool(self, name, arguments):
        """Run one tool call. Returns ``(result_text, is_error)``; never raises."""
        spec = next((t for t in self._get_tools() if t["name"] == name), None)
        if not spec:
            return f"Unknown tool: {name}", True
        if not isinstance(arguments, dict):
            return "Tool arguments must be a JSON object.", True
        schema = spec["parameters"]
        unknown = set(arguments) - set(schema.get("properties", {}))
        if unknown:
            return f"Unknown argument(s): {', '.join(sorted(unknown))}", True
        missing = [p for p in schema.get("required", []) if p not in arguments]
        if missing:
            return f"Missing required argument(s): {', '.join(missing)}", True
        method = spec["method"]
        if not method.startswith("_tool_"):
            raise ValueError(f"Tool method {method!r} must start with '_tool_'")
        try:
            # A failed tool must not leave half-written records behind.
            with self.env.cr.savepoint():
                result = getattr(self, method)(**arguments)
        except UserError as e:  # includes AccessError and ValidationError
            return str(e), True
        except (ValueError, TypeError) as e:
            return f"Invalid argument value: {e}", True
        except Exception:
            _logger.exception("ERP Assistant tool %s failed", name)
            return f"The {name} tool failed with an internal error.", True
        return json.dumps(result, default=str, ensure_ascii=False), False

    # ------------------------------------------------------------------ tools

    @api.model
    def _tool_get_context(self):
        company = self.env.company
        return {
            "user": self.env.user.name,
            "company": company.name,
            "currency": company.currency_id.name,
            "today": fields.Date.context_today(self).isoformat(),
            "language": self.env.user.lang,
        }
