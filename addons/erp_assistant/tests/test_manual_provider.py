from odoo.tests import BaseCase, tagged

from odoo.addons.erp_assistant.providers import get_provider


def reply(text):
    history = [{"role": "user", "content": "earlier question about products"}, {"role": "user", "content": text}]
    turn = get_provider("manual").chat(system="", history=history, tools=[])
    assert not turn.tool_calls
    return turn.text


@tagged("post_install", "-at_install")
class TestManualProvider(BaseCase):
    def test_keyword_routes(self):
        cases = {
            "Create an invoice for Azure Interior: 5 desks at 150": "Status: Draft",
            "Buat FAKTUR untuk Deco Addict": "Status: Draft",
            "Find customer Deco Addict": "Gemini Furniture",
            "cari pelanggan": "Gemini Furniture",
            "Show products with their prices": "Office Chair: 70.00",
            "daftar produk": "Office Chair: 70.00",
            "Hi there": "I can help you",
            "Halo!": "I can help you",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertIn(expected, reply(text))

    def test_fallback(self):
        self.assertIn("Settings > ERP Assistant", reply("What is the weather like this week?"))

    def test_every_reply_says_mockup(self):
        for text in ("invoice", "customer", "product", "hello", "something else"):
            with self.subTest(text=text):
                self.assertIn("mockup", reply(text).lower())
