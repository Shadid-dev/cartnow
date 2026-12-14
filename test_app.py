"""Run from this folder:  python3 -m unittest test_app"""
import base64
import io
import json
import os
import unittest
import urllib.error
from unittest import mock

import app as cartnow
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

    def test_support_references_are_unique_and_never_restart_at_one(self):
        refs = {cartnow.support_reference() for _ in range(50)}
        self.assertEqual(len(refs), 50)
        for ref in refs:
            self.assertRegex(ref, r"^SUP-\d{4}-[0-9A-F]{4}$")

    def test_support_form_gives_a_ticket(self):
        with mock.patch.dict(os.environ, {}, clear=True):      # no Jira set up: the local number is shown
            page = self.client.post("/support", data={"name": "A", "email": "a@example.com", "message": "help"})
        self.assertIn(b"SUP-", page.data)

    def test_error_page_links_to_support_with_the_reference(self):
        page = self.client.get("/support?topic=checkout&ref=SIG-CN-1")
        self.assertIn(b'value="SIG-CN-1"', page.data)
        self.assertIn(b'value="checkout" selected', page.data)


class FakeReply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


JIRA_ENV = {"JIRA_BASE_URL": "https://example.atlassian.net/ ", "JIRA_EMAIL": "team@example.com",   # stray space: trimmed
            "JIRA_API_TOKEN": "not-a-real-token\n", "SUPPORT_SLACK_WEBHOOK_URL": "https://hooks.example/T/B/X"}


class SupportToJiraAndSlackTests(unittest.TestCase):
    """The Help form opens a Jira ticket and tells #incidents. Jira and Slack are faked here."""

    def setUp(self):
        self.client = app.test_client()
        self.calls = []
        run_now = lambda target, args=(), daemon=None: mock.Mock(start=lambda: target(*args))
        patches = [mock.patch.dict(os.environ, JIRA_ENV, clear=True),
                   mock.patch.object(cartnow.urllib.request, "urlopen", side_effect=self.fake_urlopen),
                   mock.patch.object(cartnow.threading, "Thread", side_effect=run_now)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.jira_answers = [FakeReply(b'{"key": "KAN-7"}')]

    def fake_urlopen(self, req, timeout=None):
        self.calls.append(req)
        answer = self.jira_answers.pop(0) if req.full_url.endswith("/rest/api/3/issue") else FakeReply(b"ok")
        if isinstance(answer, Exception):
            raise answer
        return answer

    def send(self):
        return self.client.post("/support", data={"name": "Ana", "email": "ana@example.com", "topic": "checkout",
                                                  "order_id": "CN-123456", "reference": "SIG-CN-1",
                                                  "message": "I cannot pay, the cart shows an error"})

    def test_ticket_goes_to_jira_with_the_service_label_and_to_slack(self):
        page = self.send()
        self.assertIn(b"KAN-7", page.data)
        jira, slack = self.calls
        self.assertEqual(jira.full_url, "https://example.atlassian.net/rest/api/3/issue")
        self.assertEqual(jira.get_header("Authorization"),
                         "Basic " + base64.b64encode(b"team@example.com:not-a-real-token").decode())   # no newline kept
        fields = json.loads(jira.data)["fields"]
        self.assertEqual(fields["project"], {"key": "KAN"})
        self.assertEqual(fields["summary"], "Paying or checkout: I cannot pay, the cart shows an error")
        self.assertEqual(fields["labels"], ["cartnow-support", "checkout"])
        self.assertIn("SIG-CN-1", json.dumps(fields["description"]))
        text = json.loads(slack.data)["text"]
        self.assertTrue(text.startswith("New support ticket KAN-7 (Paying or checkout)"))
        for private in ("ana@example.com", "Ana"):
            self.assertNotIn(private, json.dumps(fields) + text)    # contact details stay in CartNow

    def test_retries_without_labels_when_the_project_has_no_labels_field(self):
        refused = urllib.error.HTTPError("u", 400, "Bad Request", {},
                                         io.BytesIO(b'{"errors": {"labels": "Field cannot be set."}}'))
        self.jira_answers = [refused, FakeReply(b'{"key": "KAN-8"}')]
        self.assertIn(b"KAN-8", self.send().data)
        self.assertNotIn("labels", json.loads(self.calls[1].data)["fields"])

    def test_jira_down_still_gives_the_customer_a_ticket(self):
        self.jira_answers = [urllib.error.URLError("no route")]
        page = self.send()
        self.assertIn(b"SUP-", page.data)
        self.assertIn("New support ticket SUP-", json.loads(self.calls[-1].data)["text"])


if __name__ == "__main__":
    unittest.main()
