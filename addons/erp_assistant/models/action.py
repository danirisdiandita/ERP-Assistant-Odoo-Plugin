import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import format_amount, formatLang, html2plaintext

from .access import DRAFT_STATES, NO_MAIL_CONTEXT, clean_text

_logger = logging.getLogger(__name__)

CONVERSATION_KEY = "erp_assistant_conversation_id"
EXPIRY = timedelta(hours=24)
SUMMARY_LIMIT = 300
LABEL_LIMIT = 40
PREVIEW_LIMIT = 200
RESULT_TEXT_LIMIT = 300

# Context markers that only server code can hold: an RPC context is JSON, so it
# can never carry these objects. They gate who may create and decide actions.
_PROPOSING = object()
_DECIDING = object()
DECIDED_FIELDS = frozenset({"state", "result", "error", "decided_at"})

STATES = [
    ("pending", "Waiting for approval"),
    ("done", "Done"),
    ("cancelled", "Cancelled"),
    ("expired", "Expired"),
    ("failed", "Failed"),
]
# What the model reads on its next turn about each outcome.
NOTES = {
    "done": "[Approval] The user approved: {summary}. Result: {display_name} {url}",
    "cancelled": "[Approval] The user cancelled: {summary}. Nothing was changed.",
    "expired": "[Approval] The user did not decide in time, so this expired: {summary}. Nothing was changed.",
    "failed": "[Approval] The user approved: {summary}. It failed, nothing was changed: {error}",
}
PROPOSAL_NOTE = (
    "Nothing has been written yet. The change happens only if the user clicks the approve "
    "button on the card shown in the chat. Do not say it is done: tell the user what you "
    "proposed and that they can approve or cancel it below."
)


def clean_line(value, limit):
    """One line of cleaned text, at most ``limit`` characters."""
    return " ".join(clean_text(value or "").split())[:limit].strip()


class ErpAssistantAction(models.Model):
    """A write the assistant proposed. Nothing is written until the user approves it.

    The proposed values are stored as the model sent them and are cleaned and
    checked again, as the deciding user, when the change is executed.
    """

    _name = "erp.assistant.action"
    _description = "ERP Assistant Proposed Change"
    _order = "id"

    conversation_id = fields.Many2one(
        "erp.assistant.conversation", required=True, readonly=True, index=True, ondelete="cascade"
    )
    user_id = fields.Many2one(
        "res.users", required=True, readonly=True, index=True, ondelete="cascade",
        default=lambda self: self.env.user,
    )
    company_id = fields.Many2one(
        "res.company", required=True, readonly=True, default=lambda self: self.env.company
    )
    operation = fields.Selection([("create", "Create"), ("update", "Update")], required=True, readonly=True)
    model = fields.Char(required=True, readonly=True)
    record_id = fields.Integer(readonly=True)
    values = fields.Json(readonly=True)
    summary = fields.Text(readonly=True)
    approve_label = fields.Char(readonly=True)
    cancel_label = fields.Char(readonly=True)
    preview = fields.Json(readonly=True, help="[{label, value}] rows describing exactly what will be written.")
    state = fields.Selection(STATES, required=True, default="pending", readonly=True, index=True)
    result = fields.Json(readonly=True, help="{id, display_name, url, state} of the written record.")
    error = fields.Text(readonly=True)
    decided_at = fields.Datetime(readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get("erp_assistant_action") is not _PROPOSING:
            raise AccessError(_("Only the assistant can propose changes."))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.context.get("erp_assistant_action") is not _DECIDING or set(vals) - DECIDED_FIELDS:
            raise AccessError(_("A proposed change cannot be edited."))
        return super().write(vals)

    # ---------------------------------------------------------------- propose

    @api.model
    def _propose(self, operation, model, values, summary, record_id=None, approve_label=None, cancel_label=None):
        """Check and dry-run a write, then store it as pending. Called by the write tools."""
        conversation = self.env["erp.assistant.conversation"].browse(self.env.context.get(CONVERSATION_KEY))
        if not conversation.exists() or conversation.user_id != self.env.user:
            raise UserError("Changes can only be proposed from the user's own chat.")
        if self.search_count([("conversation_id", "=", conversation.id), ("state", "=", "pending")]):
            raise UserError(
                "A proposed change is already waiting for the user's decision in this chat. Wait for "
                "the user to approve or cancel it before proposing another."
            )
        summary = clean_line(summary, SUMMARY_LIMIT) if isinstance(summary, str) else ""
        if not summary:
            raise UserError("summary must describe the change in one short sentence.")
        target, clean = self._prepare(operation, model, record_id, values)
        preview = self._preview(operation, target, clean) + self._dry_run(operation, target, clean)
        action = self.with_context(erp_assistant_action=_PROPOSING).create({
            "conversation_id": conversation.id,
            "user_id": self.env.uid,
            "company_id": self.env.company.id,
            "operation": operation,
            "model": model,
            "record_id": target.id if operation == "update" else False,
            "values": values,
            "summary": summary,
            "approve_label": clean_line(approve_label if isinstance(approve_label, str) else "", LABEL_LIMIT),
            "cancel_label": clean_line(cancel_label if isinstance(cancel_label, str) else "", LABEL_LIMIT),
            "preview": preview,
        })
        return {"status": "awaiting_approval", "action_id": action.id, "summary": summary, "note": PROPOSAL_NOTE}

    @api.model
    def _prepare(self, operation, model, record_id, values):
        """Check access and draft state, clean ``values``. Returns ``(target, clean values)``,
        where target is the empty model for a create and the record for an update."""
        access = self.env["erp.assistant.access"]
        if operation == "create":
            return access._check_creatable(model), access._clean_values(model, values, creating=True)
        records = access._check(model, "draft")
        if "state" not in records._fields:
            raise UserError(f"{model} has no draft state. The assistant can only edit drafts.")
        if isinstance(record_id, bool) or not isinstance(record_id, int):
            raise UserError("record_id must be a record ID.")
        record = records.browse(record_id).exists()
        if not record:
            raise UserError(f"No {model} with ID {record_id}. Look the record up first.")
        if record.state not in DRAFT_STATES:
            raise UserError(
                f"{clean_text(record.display_name or '', 100)} is not a draft (state: {record.state}). "
                "Only drafts can be edited; the user can change it in Odoo."
            )
        return record, access._clean_values(model, values)

    @api.model
    def _apply(self, operation, target, clean):
        """The one place that writes a proposed change. Returns the written record."""
        target = target.with_context(**NO_MAIL_CONTEXT)
        if operation == "create":
            record = target.create(clean)
        else:
            record = target
            record.write(clean)
        if "state" in record._fields and record.state not in DRAFT_STATES:
            raise UserError(f"The change would move {record._name} out of draft, so it was not saved.")
        return record

    @api.model
    def _dry_run(self, operation, target, clean):
        """Write inside a savepoint and roll it back, so errors reach the model now.
        Returns preview rows only the written record can tell, such as its total."""
        with self.env.cr.savepoint() as savepoint:
            record = self._apply(operation, target, clean)
            self.env.flush_all()
            rows = self._preview_totals(record)
            savepoint.close(rollback=True)
        return rows

    # ---------------------------------------------------------------- preview

    @api.model
    def _preview(self, operation, target, clean):
        rows = []
        if operation == "update":
            rows.append({"label": _("Record"), "value": clean_line(target.display_name, PREVIEW_LIMIT)})
        return rows + self._preview_rows(target._name, clean)

    @api.model
    def _preview_rows(self, model, clean):
        info = self.env[model].fields_get(list(clean), ["string", "type", "relation", "selection"])
        rows = []
        for name, value in clean.items():
            attrs = info[name]
            if attrs["type"] == "one2many":
                for index, (_command, _id, line) in enumerate(value or [], start=1):
                    parts = [f"{row['label']}: {row['value']}" for row in self._preview_rows(attrs["relation"], line)]
                    rows.append({
                        "label": f"{attrs['string']} {index}",
                        "value": clean_line(", ".join(parts), PREVIEW_LIMIT),
                    })
            else:
                rows.append({"label": attrs["string"], "value": self._preview_value(attrs, value)})
        return rows

    @api.model
    def _preview_value(self, attrs, value):
        ftype = attrs["type"]
        if ftype == "boolean":
            text = _("Yes") if value else _("No")
        elif value is False or value is None:
            text = ""
        elif ftype == "many2one":
            text = self.env[attrs["relation"]].browse(value).display_name
        elif ftype == "many2many":
            ids = value[0][2] if value else []
            text = ", ".join(self.env[attrs["relation"]].browse(ids).mapped("display_name"))
        elif ftype == "selection":
            text = dict(attrs.get("selection") or []).get(value, value)
        elif ftype == "html":
            text = html2plaintext(value)
        elif ftype in ("float", "monetary"):
            text = formatLang(self.env, value)
        else:
            text = str(value)
        return clean_line(text, PREVIEW_LIMIT) or _("(empty)")

    @api.model
    def _preview_totals(self, record):
        field = record._fields.get("amount_total")
        if not field or field.type != "monetary":
            return []
        if "amount_total" not in self.env["erp.assistant.access"]._safe_fields(record._name):
            return []
        currency = record[field.get_currency_field(record)]
        return [{
            "label": field._description_string(self.env),
            "value": clean_line(format_amount(self.env, record.amount_total, currency), PREVIEW_LIMIT),
        }]

    # ----------------------------------------------------------------- decide

    @api.model
    def decide_action(self, action_id, approved):
        """Approve (True) or cancel (False) one of the current user's pending changes.

        Deciding an action that is no longer pending returns it unchanged, so a
        second click never writes twice.
        """
        if not isinstance(approved, bool):
            raise UserError(_("The decision must be true or false."))
        action = self.browse(action_id).exists() if isinstance(action_id, int) else self.browse()
        if not action:
            raise UserError(_("This proposed change no longer exists."))
        action.check_access_rule("read")
        if action.user_id != self.env.user:
            raise AccessError(_("Only the person the change was proposed to can decide it."))
        if action.state == "pending":
            if action.create_date < fields.Datetime.now() - EXPIRY:
                action._close("expired")
            else:
                action._close("done" if approved else "cancelled")
        return action._card()

    def _close(self, state):
        """Move a pending action to ``state``, run it when approved, and tell the chat."""
        self.ensure_one()
        decide = self.with_context(erp_assistant_action=_DECIDING)
        # Written and flushed first: a concurrent decision on the same row now
        # fails with a serialization error and is retried, finding it decided.
        decide.write({"state": state, "decided_at": fields.Datetime.now()})
        self.env.flush_all()
        if state == "done":
            try:
                with self.env.cr.savepoint():
                    target, clean = self._prepare(self.operation, self.model, self.record_id, self.values)
                    record = self._apply(self.operation, target, clean)
                decide.write({"result": self._result(record)})
            except UserError as e:  # includes AccessError and ValidationError
                decide.write({"state": "failed", "error": str(e)})
            except Exception:
                _logger.exception("ERP Assistant action %s failed", self.id)
                decide.write({"state": "failed", "error": _("The change failed with an internal error.")})
        self.conversation_id._add_message("action", action_id=self.id, content=self._note())

    @api.model
    def _result(self, record):
        result = {
            "id": record.id,
            "display_name": clean_text(record.display_name or "", RESULT_TEXT_LIMIT),
            "url": f"/web#id={record.id}&model={record._name}&view_type=form",
        }
        if "state" in record._fields:
            result["state"] = record.state
        return result

    def _note(self):
        result = self.result or {}
        return NOTES[self.state].format(
            summary=self.summary,
            display_name=result.get("display_name", ""),
            url=result.get("url", ""),
            error=self.error or "",
        )

    def _card(self):
        """What the chat screen shows for this action."""
        return {
            "id": self.id,
            "state": self.state,
            "operation": self.operation,
            "summary": self.summary,
            "approve_label": self.approve_label or _("Approve and execute"),
            "cancel_label": self.cancel_label or _("Cancel"),
            "preview": self.preview or [],
            "result": self.result or False,
            "error": self.error or False,
        }
