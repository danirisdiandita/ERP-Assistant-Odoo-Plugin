from odoo import _, api, models
from odoo.exceptions import UserError


class ErpAssistantAction(models.Model):
    _inherit = "erp.assistant.action"

    # A catalogue spec may list ``restores``: the fields the action changes, when putting
    # their old values back is all it takes to undo it.

    @api.model
    def _apply_action(self, change):
        names = change.spec.get("restores")
        if not names:
            return super()._apply_action(change)
        before = self._snapshot(change.target, names)
        result, _undo = super()._apply_action(change)
        return result, {"before": before, "after": self._snapshot(change.target, names)}

    @api.model
    def _apply_undo(self, change):
        undo = change.spec.undo
        if change.spec.operation != "action" or "before" not in undo:
            return super()._apply_undo(change)
        change.target.write(undo["before"])
        self.env.flush_all()
        return change.target, None

    def _check_undoable(self):
        super()._check_undoable()
        if self.operation == "action" and "after" in self.undo:
            record = self._undo_target()
            if self._snapshot(record, list(self.undo["after"])) != self.undo["after"]:
                raise UserError(_("%s was changed since, so undoing this could lose that work.", record.display_name))
