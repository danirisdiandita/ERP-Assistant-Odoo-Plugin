import json
import logging

from odoo import _, api, http
from odoo.exceptions import UserError
from odoo.http import request
from odoo.modules.registry import Registry

_logger = logging.getLogger(__name__)


def _parse_id(value):
    return int(value) if value and value.isdigit() else False


def _parse_company_ids(value):
    try:
        ids = json.loads(value or "[]")
    except ValueError:
        return []
    return [i for i in ids if isinstance(i, int)] if isinstance(ids, list) else []


def _line(event):
    return (json.dumps(event) + "\n").encode()


def _stream(dbname, uid, context, conversation_id, text, files):
    # Odoo closes the request's cursor before it sends the body, so the reply
    # runs in its own transaction: committed at the end, rolled back on an
    # error or when the browser disconnects mid-reply.
    with Registry(dbname).check_signaling().cursor() as cr:
        env = api.Environment(cr, uid, context)
        try:
            for event in env["erp.assistant.conversation"]._chat_events(conversation_id, text, files):
                yield _line(event)
        except UserError as e:
            cr.rollback()
            yield _line({"type": "error", "message": e.args[0]})
        except Exception:
            cr.rollback()
            _logger.exception("ERP Assistant chat stream failed")
            yield _line({"type": "error", "message": _("Something went wrong. Please try again.")})


class ErpAssistantChat(http.Controller):
    @http.route("/erp_assistant/chat/stream", type="http", auth="user", methods=["POST"])
    def chat_stream(self, text="", conversation_id="", allowed_company_ids="", **kwargs):
        """Send a chat message; the reply streams back as newline-delimited JSON
        events (see ``erp.assistant.conversation._chat_events``)."""
        context = dict(request.env.context)
        company_ids = _parse_company_ids(allowed_company_ids)
        if company_ids:
            context["allowed_company_ids"] = company_ids
        # Read the uploads now: they are closed with the request, before the body is sent.
        files = [(f.filename or "file", f.read()) for f in request.httprequest.files.getlist("files")]
        body = _stream(request.db, request.env.uid, context, _parse_id(conversation_id), text, files)
        return request.make_response(body, headers=[
            ("Content-Type", "application/x-ndjson; charset=utf-8"),
            ("Cache-Control", "no-cache"),
            ("X-Accel-Buffering", "no"),
        ])
