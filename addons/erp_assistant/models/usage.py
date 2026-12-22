from odoo import api, models


class ErpAssistantUsage(models.AbstractModel):
    """Token use of every model call. The agent loop calls both hooks on each step."""

    _name = "erp.assistant.usage"
    _description = "ERP Assistant Usage"

    @api.model
    def _check_budget(self):
        """Raise ``ProviderError`` when the current user has no budget left."""

    @api.model
    def _record(self, message, turn):
        """Store the tokens of ``turn``, the ``ProviderTurn`` behind the assistant ``message``."""
