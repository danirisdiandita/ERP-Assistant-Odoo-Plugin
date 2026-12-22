import json

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError

from ..providers import ProviderError, get_provider, resolve_api_key
from .action import CONVERSATION_KEY
from .message import check_files

MAX_STEPS = 10
SESSION_PAGE = 30
SESSION_PAGE_MAX = 100
CHAT_ROLES = ("user", "assistant", "error")
# Tools whose results the chat shows as cards: tool name -> method building the cards.
CARD_TOOLS = {"find_apps": "_apps_card", "request_app_access": "_access_card", "propose_plan": "_plan_card"}


def _text_events(stream):
    """Yield a provider stream's text as events; returns its ``ProviderTurn``."""
    while True:
        try:
            piece = next(stream)
        except StopIteration as stop:
            return stop.value
        yield {"type": "text", "text": piece}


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

    def write(self, vals):
        if "user_id" in vals and not self.env.is_superuser():
            raise UserError(_("A conversation cannot be moved to another user."))
        return super().write(vals)

    # ---------------------------------------------------------------- chat API

    def _chat_session(self):
        return {"id": self.id, "name": self.name}

    @api.model
    def get_chat_sessions(self, offset=0, limit=SESSION_PAGE):
        """A page of the user's chats, most recent first: ``{sessions, has_more}``.

        The sidebar asks for the next page with ``offset`` = the chats it has loaded,
        and keeps its list in step (a sent chat moves to the top, a deleted one is
        removed), so offsets stay aligned with this order.
        """
        offset = max(int(offset or 0), 0)
        limit = min(max(int(limit or SESSION_PAGE), 1), SESSION_PAGE_MAX)
        conversations = self.search(
            [("user_id", "=", self.env.uid)], order="write_date desc, id desc", offset=offset, limit=limit + 1
        )
        return {
            "sessions": [conv._chat_session() for conv in conversations[:limit]],
            "has_more": len(conversations) > limit,
        }

    def get_chat_messages(self):
        """Visible messages. Decided changes show where they were decided; a pending
        one is shown last, which is where its outcome will be appended."""
        self.ensure_one()
        messages = []
        # Cards from tool results show under the reply that follows the call.
        cards = []
        shown = self.env["erp.assistant.action"]
        for msg in self.message_ids:
            if msg.role == "tool" and msg.tool_name in CARD_TOOLS and not msg.is_error:
                cards += getattr(self, CARD_TOOLS[msg.tool_name])(msg, self._tool_result(msg))
                continue
            if msg.role == "user":
                messages += cards
                cards = []
            if msg.role == "action" and msg.action_id in shown:
                continue  # Undone later: its card already shows that.
            if msg.role == "action" and msg.action_id:
                shown |= msg.action_id
                messages.append({"id": msg.id, "role": "action", "action": msg.action_id._card()})
            elif msg.role in CHAT_ROLES and (msg.content or msg.attachment_ids):
                messages.append(
                    {"id": msg.id, "role": msg.role, "content": msg.content or "", "files": msg._chat_files()}
                )
                if msg.role == "assistant":
                    messages += cards
                    cards = []
        messages += cards
        for action in self._pending_actions():
            messages.append({"id": f"action-{action.id}", "role": "action", "action": action._card()})
        return messages

    @api.model
    def _tool_result(self, msg):
        try:
            result = json.loads(msg.content or "{}")
        except ValueError:
            return {}
        return result if isinstance(result, dict) else {}

    def _apps_card(self, msg, result):
        """The apps of a find_apps result as they are now, so the card shows an app
        installed since and links to its menu."""
        found = result.get("apps") or []
        names = [app.get("module") for app in found if isinstance(app, dict) and app.get("module")]
        modules = self.env["ir.module.module"].search([("name", "in", names)])
        modules = modules.sorted(lambda m: names.index(m.name))
        if not modules:
            return []
        return [{
            "id": f"apps-{msg.id}",
            "role": "apps",
            "apps": self.env["erp.assistant.agent"]._apps_info(modules),
            "can_install": self.env.user.has_group("base.group_system"),
        }]

    def _access_card(self, msg, result):
        """An App access request, with the app's level as it is now."""
        app = result.get("app")
        if result.get("status") != "card_shown" or not isinstance(app, str):
            return []
        module = self.env["ir.module.module"].search([("name", "=", app)], limit=1)
        return [{
            "id": f"access-{msg.id}",
            "role": "access",
            "app": app,
            "name": module.shortdesc or app,
            "icon": module.icon,
            "reason": result.get("reason") or "",
            "requested": result.get("level"),
            "level": self.env["erp.assistant.access"]._app_levels().get(app, "off"),
            "can_change": self.env.is_system(),
        }]

    def _current_plan(self):
        return self.env["erp.assistant.plan"].search([("conversation_id", "=", self.id)], order="id desc", limit=1)

    def _plan_card(self, msg, result):
        plan = self.env["erp.assistant.plan"].browse(result.get("plan_id")).exists()
        return [{"id": f"plan-{msg.id}", "role": "plan", "plan": plan._card()}] if plan else []

    def unlink(self):
        for action in self.env["erp.assistant.action"].search(
            [("conversation_id", "in", self.ids), ("state", "=", "pending")]
        ):
            action._close("expired")
        return super().unlink()

    def _pending_actions(self):
        return self.env["erp.assistant.action"].search([("conversation_id", "=", self.id), ("state", "=", "pending")])

    @api.model
    def send_chat_message(self, conversation_id, text, files=()):
        """Send a message and wait for the whole reply; returns ``{session, messages}``."""
        for event in self._chat_events(conversation_id, text, files):
            pass
        return {"session": event["session"], "messages": event["messages"]}

    @api.model
    def _chat_events(self, conversation_id, text, files=()):
        """Send a message, with ``files`` as ``(name, bytes)`` pairs, and yield the
        reply as it is made. With no text and no files it continues the chat after
        a decision (an approval card or App access), whose note is its last message.
        Events:

        ``{"type": "session", "session"}`` once the message is stored,
        ``{"type": "text", "text"}`` for each piece of the reply,
        ``{"type": "tool", "name"}`` when a tool starts, and last
        ``{"type": "done", "session", "messages"}`` with the saved chat.
        """
        text = (text or "").strip()
        files = list(files)
        resume = not text and not files
        if resume and not conversation_id:
            raise UserError(_("Type a message first."))
        check_files(files)
        status = self.env["erp.assistant.connection"].get_status()
        if not status["connected"]:
            raise UserError(_("No AI provider is connected. Use the Connect AI button to connect one."))
        if not status["can_use"]:
            raise AccessError(_("You don't have access to the AI assistant. Ask your administrator."))
        self.env["erp.assistant.connection"]._check_not_paused()
        conversation = self.browse(conversation_id) if conversation_id else self.create({})
        conversation.ensure_one()
        if resume and conversation.message_ids[-1:].role != "action":
            raise UserError(_("Type a message first."))
        # Always write, even with no values: it bumps write_date so the session
        # moves to the top of the list, and checks write access to the record.
        conversation.write({} if conversation.message_ids else {"name": (text or files[0][0])[:60]})
        if not resume:
            for action in conversation._pending_actions():
                action._close("expired")
            attachments = self.env["ir.attachment"].create([
                {"name": name, "raw": raw, "res_model": self._name, "res_id": conversation.id}
                for name, raw in files
            ])
            conversation._add_message("user", content=text, attachment_ids=[Command.set(attachments.ids)])
        yield {"type": "session", "session": conversation._chat_session()}
        yield from conversation._run_agent()
        yield {
            "type": "done",
            "session": conversation._chat_session(),
            "messages": conversation.get_chat_messages(),
        }

    # ------------------------------------------------------------------- agent

    def _get_provider(self):
        # Settings are system parameters, which only admins may read: sudo to
        # fetch them. Keys never leave the server.
        params = self.env["ir.config_parameter"].sudo()
        name = params.get_param("erp_assistant.provider")
        if not name:
            raise ProviderError(_("No AI provider connected. Use the Connect AI button to connect one."))
        return get_provider(
            name,
            model=params.get_param("erp_assistant.model") or None,
            api_key=resolve_api_key(name, params.get_param(f"erp_assistant.{name}_api_key")),
        )

    def _run_agent(self):
        """Run the tool loop until the model answers without calling a tool,
        yielding text and tool events (see ``_chat_events``)."""
        self.ensure_one()
        agent = self.env["erp.assistant.agent"].with_context(**{CONVERSATION_KEY: self.id})
        system = agent._get_system_prompt()
        tools = agent._get_tool_definitions()
        try:
            provider = self._get_provider()
        except ProviderError as e:
            self._add_message("error", content=str(e))
            return
        for _step in range(MAX_STEPS):
            try:
                self.env["erp.assistant.usage"]._check_budget()
                stream = provider.stream(system=system, history=self._history(), tools=tools)
                turn = yield from _text_events(stream)
            except ProviderError as e:
                self._add_message("error", content=str(e))
                return
            message = self._add_message(
                "assistant",
                content=turn.text,
                tool_calls=[{"id": c.id, "name": c.name, "arguments": c.arguments} for c in turn.tool_calls],
                provider=provider.name,
                model=turn.model,
                raw=turn.raw,
            )
            self.env["erp.assistant.usage"]._record(message, turn)
            if turn.stop == "refusal":
                self._add_message("error", content=_("The model declined this request."))
                return
            if turn.stop == "max_tokens":
                self._add_message("error", content=_("The answer was cut off because it was too long."))
                return
            if not turn.tool_calls:
                return
            for call in turn.tool_calls:
                yield {"type": "tool", "name": call.name}
                result, is_error = agent._run_tool(call.name, call.arguments)
                self._add_message(
                    "tool", content=result, tool_call_id=call.id, tool_name=call.name, is_error=is_error
                )
        self._add_message("error", content=_("Stopped after %s steps without a final answer.", MAX_STEPS))

    def _add_message(self, role, **vals):
        return self.env["erp.assistant.message"].create({"conversation_id": self.id, "role": role, **vals})

    def _history(self):
        """The conversation in the provider-neutral format (see providers/base.py).

        Decision notes (approvals, App access) are recorded after the assistant's
        last turn. They are joined into the next user message, or are a user turn of
        their own when the assistant continued after them: the history keeps
        alternating user and assistant turns for every provider.
        """
        history = []
        notes = []
        for msg in self.message_ids:
            if msg.role == "action":
                notes.append(msg.content or "")
            elif msg.role == "user":
                history.append({
                    "role": "user",
                    "content": "\n\n".join(filter(None, [*notes, msg.content])),
                    "files": msg._history_files(),
                })
                notes = []
            elif msg.role == "assistant":
                if notes:
                    history.append({"role": "user", "content": "\n\n".join(notes)})
                    notes = []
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
        if notes:
            history.append({"role": "user", "content": "\n\n".join(notes)})
        return history
