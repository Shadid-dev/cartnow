"""Run from this folder:  python3 -m unittest test_app"""
import unittest

from app import app, order_total


class OrderTotalTests(unittest.TestCase):
    def test_total_without_code(self):
        self.assertEqual(order_total({"mug": 2}, "")["total"], 3000)

    def test_welcome10_takes_ten_percent_off(self):
        totals = order_total({"hoodie": 1}, "welcome10")
        self.assertEqual((totals["discount"], totals["total"]), (450, 4050))

    def test_unknown_code_changes_nothing(self):
        self.assertEqual(order_total({"sticker": 3}, "NOPE")["total"], 900)

    def test_several_products(self):
        self.assertEqual(order_total({"mug": 1, "cap": 2}, None)["subtotal"], 1500 + 2 * 2200)


class PageTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_shop_and_health(self):
        self.assertIn(b"On-call Hoodie", self.client.get("/").data)
        self.assertEqual(self.client.get("/health").get_json()["status"], "ok")

    def test_full_purchase_with_discount(self):
        self.client.post("/cart/add", data={"product": "hoodie", "quantity": "1"})
        page = self.client.post("/checkout", data={"action": "place", "code": "WELCOME10",
                                                   "name": "Test Customer", "email": "t@example.com"},
                                follow_redirects=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"$40.50", page.data)
        self.assertEqual(self.client.get("/cart").status_code, 200)   # cart was emptied

    def test_support_form_gives_a_ticket(self):
        page = self.client.post("/support", data={"name": "A", "email": "a@example.com", "message": "help"})
        self.assertIn(b"SUP-", page.data)


if __name__ == "__main__":
    unittest.main()
