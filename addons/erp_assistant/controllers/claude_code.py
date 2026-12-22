import hashlib
import hmac
import secrets

from werkzeug.urls import url_encode

from odoo import _, http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from ..providers.claude_code_provider import find_bridge

SESSION_KEY = "erp_assistant_claude_code"


def _back_to_settings(result):
    return request.redirect(f"/web#action=erp_assistant.settings&claude_code={result}")


class ErpAssistantClaudeCode(http.Controller):
    """Connects the administrator's Claude Code as an app signs in with a web service: their browser
    visits the bridge's own page, and returns with a code only this session can use."""

    @http.route("/erp_assistant/claude_code/connect", type="http", auth="user", methods=["GET"])
    def connect(self):
        if not request.env.is_system():
            raise AccessError(_("Only administrators can change the AI provider."))
        state, page_port = find_bridge()
        if state == "missing":
            return _back_to_settings("missing")
        asked = {"state": secrets.token_urlsafe(32), "verifier": secrets.token_urlsafe(32)}
        request.session[SESSION_KEY] = asked
        query = url_encode({
            "return": request.httprequest.host_url.rstrip("/") + "/erp_assistant/claude_code/callback",
            "challenge": hashlib.sha256(asked["verifier"].encode()).hexdigest(),
            "state": asked["state"],
        })
        return request.redirect(f"http://127.0.0.1:{page_port}/connect?{query}", local=False)

    @http.route("/erp_assistant/claude_code/callback", type="http", auth="user", methods=["GET"])
    def callback(self, state="", code="", cancelled="", **_kwargs):
        asked = request.session.pop(SESSION_KEY, None)
        # Another site could otherwise finish a connection the user never started.
        if not asked or not hmac.compare_digest(asked["state"].encode(), state.encode()):
            return _back_to_settings("failed")
        if cancelled:
            return _back_to_settings("cancelled")
        try:
            request.env["erp.assistant.connection"]._connect_claude_code(code, asked["verifier"])
        except UserError:
            return _back_to_settings("failed")
        return _back_to_settings("connected")
