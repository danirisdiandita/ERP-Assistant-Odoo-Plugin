import json
import re

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..providers import DEFAULT_PROVIDER, ProviderError, get_provider

MAX_STEPS = 10
_URL_RE = re.compile(r"(https?://[^\s<)\]]+|/web#[^\s<)\]]+)")


class ErpAssistantConversation(models.Model):
    _name = "erp.assistant.conversation"
    _description = "ERP Assistant Conversation"
    _order = "write_date desc, id desc"

    name = fields.Char(required=True, default=lambda self: _("New chat"))
    user_id = fields.Many2one(
        "res.users", required=True, readonly=True, index=True, ondelete="cascade",
        default=lambda self: self.env.user,
    )
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    message_ids = fields.One2many("erp.assistant.message", "conversation_id")
    prompt = fields.Text()
    transcript_html = fields.Html(compute="_compute_transcript_html", sanitize=False)

    def write(self, vals):
        if "user_id" in vals and not self.env.is_superuser():
            raise UserError(_("A conversation cannot be moved to another user."))
        return super().write(vals)

    # ----------------------------------------------------------------- actions

    def action_send(self):
        self.ensure_one()
        text = (self.prompt or "").strip()
        if not text:
            raise UserError(_("Type a message first."))
        if not self.message_ids:
            self.name = text[:60]
        self.prompt = False
        self._add_message("user", content=text)
        self._run_agent()
        return True

    # ------------------------------------------------------------------- agent

    def _get_provider(self):
        # Settings are system parameters, which only admins may read: sudo to
        # fetch them. Keys never leave the server.
        params = self.env["ir.config_parameter"].sudo()
        name = params.get_param("erp_assistant.provider") or DEFAULT_PROVIDER
        return get_provider(
            name,
            model=params.get_param("erp_assistant.model") or None,
            api_key=params.get_param(f"erp_assistant.{name}_api_key") or None,
        )

    def _run_agent(self):
        """Run the tool loop until the model answers without calling a tool."""
        self.ensure_one()
        agent = self.env["erp.assistant.agent"]
        system = agent._get_system_prompt()
        tools = agent._get_tool_definitions()
        try:
            provider = self._get_provider()
        except ProviderError as e:
            self._add_message("error", content=str(e))
            return
        for _step in range(MAX_STEPS):
            try:
                turn = provider.chat(system=system, history=self._history(), tools=tools)
            except ProviderError as e:
                self._add_message("error", content=str(e))
                return
            self._add_message(
                "assistant",
                content=turn.text,
                tool_calls=[{"id": c.id, "name": c.name, "arguments": c.arguments} for c in turn.tool_calls],
                provider=provider.name,
                model=turn.model,
                raw=turn.raw,
            )
            if turn.stop == "refusal":
                self._add_message("error", content=_("The model declined this request."))
                return
            if turn.stop == "max_tokens":
                self._add_message("error", content=_("The answer was cut off because it was too long."))
                return
            if not turn.tool_calls:
                return
            for call in turn.tool_calls:
                result, is_error = agent._run_tool(call.name, call.arguments)
                self._add_message(
                    "tool", content=result, tool_call_id=call.id, tool_name=call.name, is_error=is_error
                )
        self._add_message("error", content=_("Stopped after %s steps without a final answer.", MAX_STEPS))

    def _add_message(self, role, **vals):
        return self.env["erp.assistant.message"].create({"conversation_id": self.id, "role": role, **vals})

    def _history(self):
        """The conversation in the provider-neutral format (see providers/base.py)."""
        history = []
        for msg in self.message_ids:
            if msg.role == "user":
                history.append({"role": "user", "content": msg.content or ""})
            elif msg.role == "assistant":
                history.append({
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": msg.tool_calls or [],
                    "provider": msg.provider,
                    "raw": msg.raw,
                })
            elif msg.role == "tool":
                history.append({
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id,
                    "name": msg.tool_name,
                    "content": msg.content or "",
                    "is_error": msg.is_error,
                })
        return history

    # -------------------------------------------------------------- transcript

    @api.depends("message_ids.content", "message_ids.role")
    def _compute_transcript_html(self):
        for conv in self:
            parts = [self._render_message(m) for m in conv.message_ids]
            conv.transcript_html = Markup("").join(parts) or Markup(
                '<p class="text-muted">%s</p>'
            ) % _("Ask something below, e.g. \"Create an invoice for Azure Interior: 5 desks at 150\".")

    @staticmethod
    def _format_text(text):
        html = str(escape(text or ""))
        html = _URL_RE.sub(r'<a href="\1" target="_blank">\1</a>', html)
        return Markup(html.replace("\n", "<br/>"))

    def _render_message(self, msg):
        if msg.role == "user":
            return Markup(
                '<div class="d-flex justify-content-end mb-2">'
                '<div class="bg-primary text-white rounded px-3 py-2" style="max-width:75%%">%s</div></div>'
            ) % self._format_text(msg.content)
        if msg.role == "assistant":
            html = Markup("")
            if msg.content:
                html += Markup(
                    '<div class="d-flex mb-2"><div class="bg-light border rounded px-3 py-2" '
                    'style="max-width:75%%">%s</div></div>'
                ) % self._format_text(msg.content)
            for call in msg.tool_calls or []:
                html += Markup('<div class="small text-muted mb-1">&#128295; %s %s</div>') % (
                    call.get("name"), json.dumps(call.get("arguments"), ensure_ascii=False)[:300]
                )
            return html
        if msg.role == "tool":
            if msg.is_error:
                return Markup('<div class="small text-danger mb-1">&#10007; %s: %s</div>') % (
                    msg.tool_name, (msg.content or "")[:300]
                )
            return Markup('<div class="small text-muted mb-2">&#10003; %s done</div>') % msg.tool_name
        return Markup('<div class="alert alert-warning py-2">%s</div>') % (msg.content or "")
