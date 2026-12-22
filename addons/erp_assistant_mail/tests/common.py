import json

from odoo.addons.erp_assistant.tests.common import chat_agent, run_tool


class ActionCase:
    """Proposes, approves and refuses changes the way the chat does."""

    def act_as(self, user, **levels):
        """Start a chat as ``user`` with these apps at these levels and the others off."""
        self.env["ir.config_parameter"].set_param("erp_assistant.app_access", json.dumps(levels))
        self.agent = chat_agent(self.env(user=user))

    def call(self, tool, **arguments):
        result, is_error = run_tool(self.agent, tool, arguments)
        self.assertFalse(is_error, result)
        return json.loads(result)

    def refused(self, tool, **arguments):
        result, is_error = run_tool(self.agent, tool, arguments)
        self.assertTrue(is_error, result)
        return result

    def propose(self, tool, **arguments):
        return self.agent.env["erp.assistant.action"].browse(self.call(tool, **arguments)["action_id"])

    @staticmethod
    def _run_arguments(name, record, params):
        return {"action": name, "model": record._name, "record_id": record.id, "params": params}

    def propose_action(self, name, record, **params):
        return self.propose("run_action", **self._run_arguments(name, record, params))

    def refuse_action(self, name, record, **params):
        return self.refused("run_action", **self._run_arguments(name, record, params))

    def approve(self, action):
        card = action.decide_action(action.id, True)
        self.assertEqual(card["state"], "done", card["error"])
        return card

    def run_action(self, name, record, **params):
        return self.approve(self.propose_action(name, record, **params))

    def rows(self, action):
        return [(row["label"], row["value"]) for row in action.preview]
