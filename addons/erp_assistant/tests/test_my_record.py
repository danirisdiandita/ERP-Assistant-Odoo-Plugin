from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestMyRecord(TransactionCase):
    def test_total_computed(self):
        rec = self.env["erp_assistant.record"].create(
            {"name": "Test", "quantity": 3, "unit_price": 10.0}
        )
        self.assertEqual(rec.total, 30.0)

    def test_state_flow(self):
        rec = self.env["erp_assistant.record"].create({"name": "Flow"})
        rec.action_confirm()
        self.assertEqual(rec.state, "confirmed")
        rec.action_done()
        self.assertEqual(rec.state, "done")

    def test_negative_price_rejected(self):
        with self.assertRaises(ValidationError):
            self.env["erp_assistant.record"].create({"name": "Bad", "unit_price": -1})
