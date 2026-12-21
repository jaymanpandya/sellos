"""SOS-P6-03: the gateway interface, the Razorpay adapter and recurring payments, against a fake Razorpay.
Creation, renewal, failure, cancellation, a replayed webhook, and the webhook's refusals."""

import json
from datetime import UTC, datetime
from functools import partial
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from sellos.access import webhooks
from sellos.billing import razorpay_webhook, subscriptions
from sellos.billing.gateway import Gateway, GatewayError
from sellos.billing.razorpay import RazorpayGateway
from sellos.tests.fake_razorpay import PERIOD_SECONDS, START, WEBHOOK_SECRET, FakeRazorpay, body_of, sign


def day(unix):
	return datetime.fromtimestamp(unix, UTC).date()


PATH = "/api/method/sellos.billing.razorpay_webhook.razorpay_event"


def post(event=None, body=None, secret=WEBHOOK_SECRET, event_id="evt_1", signature=None):
	"""Call the webhook as Razorpay does: a signed JSON post, as a guest."""
	body = body if body is not None else body_of(event)
	headers = {"Content-Type": "application/json", "X-Razorpay-Event-Id": event_id}
	if signature is not False:
		headers["X-Razorpay-Signature"] = signature or sign(body, secret)
	builder = EnvironBuilder(
		method="POST", path=PATH, base_url="https://control.example", data=body, headers=headers
	)
	frappe.local.request = Request(builder.get_environ())
	frappe.local.response = frappe._dict()
	frappe.set_user("Guest")
	try:
		answer = razorpay_webhook.razorpay_event()
	finally:
		frappe.set_user("Administrator")
	return answer, frappe.local.response.get("http_status_code")


class TestRazorpayRecurring(IntegrationTestCase):
	"""SOS-P6-03: a subscription is created and renews, webhooks update it idempotently, failures are recorded."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		frappe.cache.delete_keys("sellos_webhook_rate")
		settings = frappe.get_doc("SellOS Settings")
		settings.razorpay_webhook_secret = WEBHOOK_SECRET
		settings.save(ignore_permissions=True)
		self.fake = FakeRazorpay()
		self.gateway = RazorpayGateway(transport=self.fake)
		plan = frappe.get_doc(
			{
				"doctype": "Plan",
				"plan_name": "P603 Growth",
				"max_users": 5,
				"monthly_price": 4999,
				"gateway_plan_id": "plan_fake_growth",
			}
		).insert()
		tenant = frappe.get_doc(
			{
				"doctype": "Tenant",
				"tenant_id": "p603acme",
				"company_name": "P603 Acme Realty",
				"admin_email": "owner-p603acme@example.com",
			}
		).insert()
		self.subscription = frappe.get_doc(
			{
				"doctype": "Subscription",
				"tenant": tenant.name,
				"plan": plan.name,
				"billing_cycle": "Monthly",
				"start_date": "2027-01-15",
				"status": "Trial",
			}
		).insert()
		self.link = subscriptions.start_subscription(self.subscription.name, self.gateway)
		self.sub_id = self.reload().gateway_subscription_id

	def reload(self):
		return frappe.get_doc("Subscription", self.subscription.name)

	def payments(self):
		return frappe.get_all(
			"Payment", filters={"reference": ["like", "pay_%"]}, fields=["amount", "method", "reference"]
		)

	def test_the_adapter_is_a_gateway_and_creates_a_subscription(self):
		self.assertIsInstance(self.gateway, Gateway)
		doc = self.reload()
		self.assertEqual((doc.gateway, doc.gateway_status), ("Razorpay", "created"))
		self.assertTrue(self.sub_id.startswith("sub_fake"))
		self.assertTrue(self.link.startswith("https://"))
		self.assertEqual(self.fake.calls, [("POST", "/subscriptions")])
		with self.assertRaises(frappe.ValidationError):
			subscriptions.start_subscription(self.subscription.name, self.gateway)

	def test_a_plan_without_a_gateway_plan_is_refused(self):
		frappe.db.set_value("Plan", self.subscription.plan, "gateway_plan_id", "")
		frappe.db.set_value("Subscription", self.subscription.name, "gateway_subscription_id", "")
		with self.assertRaises(frappe.ValidationError):
			subscriptions.start_subscription(self.subscription.name, self.gateway)

	def test_renewals_issue_an_invoice_and_take_the_payment(self):
		event = self.fake.renew(self.sub_id, "pay_1", at=START, method="upi")
		self.assertEqual(post(event, event_id="evt_a")[0], "ok")
		doc = self.reload()
		self.assertEqual(doc.status, "Active")
		self.assertEqual(str(doc.current_period_end), str(day(START + PERIOD_SECONDS)))
		self.assertEqual(self.payments(), [{"amount": 4999.0, "method": "UPI", "reference": "pay_1"}])
		invoice = frappe.get_all(
			"Invoice", filters={"subscription": doc.name}, fields=["status", "total", "amount_paid"]
		)
		self.assertEqual(invoice, [{"status": "Paid", "total": 4999.0, "amount_paid": 4999.0}])
		# the next month renews again
		renewal = self.fake.renew(self.sub_id, "pay_2", at=START + PERIOD_SECONDS)
		self.assertEqual(post(renewal, event_id="evt_b")[0], "ok")
		self.assertEqual(len(self.payments()), 2)
		self.assertEqual(frappe.db.count("Invoice", {"subscription": doc.name, "status": "Paid"}), 2)
		self.assertEqual(str(self.reload().current_period_end), str(day(START + 2 * PERIOD_SECONDS)))

	def test_a_replayed_webhook_changes_nothing(self):
		event = self.fake.renew(self.sub_id, "pay_1")
		self.assertEqual(post(event, event_id="evt_a")[0], "ok")
		counts = {d: frappe.db.count(d) for d in ("Invoice", "Payment", "Webhook Event")}
		self.assertEqual(post(event, event_id="evt_a")[0], "ignored")
		self.assertEqual({d: frappe.db.count(d) for d in counts}, counts)
		# the same charge delivered again under a new event id is also recorded once
		self.assertEqual(post(event, event_id="evt_other")[0], "ok")
		self.assertEqual(
			{d: frappe.db.count(d) for d in ("Invoice", "Payment")},
			{d: counts[d] for d in ("Invoice", "Payment")},
		)

	def test_a_failed_payment_is_recorded_and_the_subscription_is_past_due(self):
		event = self.fake.fail_payment(self.sub_id, "pay_bad", at=START)
		self.assertEqual(post(event, event_id="evt_f")[0], "ok")
		self.assertEqual(self.reload().status, "Past due")
		failures = frappe.get_all(
			"Payment Failure",
			filters={"subscription": self.subscription.name},
			fields=["gateway_payment_id", "amount", "reason"],
		)
		self.assertEqual(
			failures,
			[
				{
					"gateway_payment_id": "pay_bad",
					"amount": 4999.0,
					"reason": "Your card was declined by the bank.",
				}
			],
		)
		self.assertEqual(frappe.db.count("Payment", {"reference": "pay_bad"}), 0)
		self.assertEqual(post(event, event_id="evt_f2")[0], "ok")
		self.assertEqual(frappe.db.count("Payment Failure", {"gateway_payment_id": "pay_bad"}), 1)
		# a later successful retry brings it back to Active
		self.assertEqual(
			post(self.fake.renew(self.sub_id, "pay_ok", at=START + 100), event_id="evt_r")[0], "ok"
		)
		self.assertEqual(self.reload().status, "Active")

	def test_an_out_of_order_event_is_ignored(self):
		later = self.fake.renew(self.sub_id, "pay_1", at=START + 500)
		self.assertEqual(post(later, event_id="evt_late")[0], "ok")
		earlier = self.fake.fail_payment(self.sub_id, "pay_old", at=START + 100)
		self.assertEqual(post(earlier, event_id="evt_early")[0], "ignored")
		self.assertEqual((self.reload().status, frappe.db.count("Payment Failure")), ("Active", 0))

	def test_cancellation_through_the_gateway_and_the_webhook(self):
		subscriptions.cancel_subscription(self.subscription.name, self.gateway, at_cycle_end=True)
		self.assertEqual(self.reload().status, "Trial")  # until the provider says it is over
		event = self.fake.event("subscription.cancelled", self.sub_id, START + 10)
		self.assertEqual(post(event, event_id="evt_c")[0], "ok")
		doc = self.reload()
		self.assertEqual((doc.status, doc.gateway_status), ("Cancelled", "cancelled"))
		self.assertTrue(doc.cancelled_on)
		# a late renewal never reopens it
		self.assertEqual(
			post(self.fake.renew(self.sub_id, "pay_9", at=START + 20), event_id="evt_x")[0], "ignored"
		)
		self.assertEqual(self.reload().status, "Cancelled")

	def test_cancel_now_marks_the_record_cancelled(self):
		subscriptions.cancel_subscription(self.subscription.name, self.gateway)
		self.assertEqual(self.reload().status, "Cancelled")
		self.assertEqual(self.fake.subscriptions[self.sub_id]["status"], "cancelled")

	def test_the_webhook_refuses_a_bad_signature_without_writing(self):
		event = self.fake.renew(self.sub_id, "pay_1")
		before = {d: frappe.db.count(d) for d in ("Invoice", "Payment", "Webhook Event")}
		for kwargs in ({"secret": "wrong-secret"}, {"signature": False}, {"signature": "00"}):
			answer, status = post(event, **kwargs)
			self.assertEqual((answer, status), ("refused", 403))
		self.assertEqual({d: frappe.db.count(d) for d in before}, before)
		self.assertEqual(self.reload().status, "Trial")

	def test_the_webhook_refuses_without_a_saved_secret(self):
		settings = frappe.get_doc("SellOS Settings")
		settings.razorpay_webhook_secret = ""
		settings.save(ignore_permissions=True)
		self.assertEqual(post(self.fake.renew(self.sub_id, "pay_1")), ("refused", 403))

	def test_an_oversized_body_is_refused(self):
		body = b"{" + b" " * razorpay_webhook.MAX_BODY_BYTES + b"}"
		self.assertEqual(post(body=body), ("too large", 413))
		self.assertEqual(frappe.db.count("Payment"), 0)

	def test_the_webhook_is_rate_limited_per_tenant(self):
		event = self.fake.event("subscription.activated", self.sub_id, START)
		# One fixed clock for the burst, so it can not straddle a minute boundary and split the count.
		same_minute = partial(webhooks.over_rate_limit, now=1_700_000_000)
		with patch("sellos.access.webhooks.over_rate_limit", same_minute):
			answers = [
				post(event, event_id=f"evt_{n}")[1] for n in range(razorpay_webhook.REQUESTS_PER_MINUTE + 1)
			]
		self.assertEqual(answers.count(429), 1)
		self.assertEqual(answers[-1], 429)

	def test_an_unknown_subscription_or_event_is_ignored(self):
		unknown = {
			"event": "subscription.charged",
			"created_at": START,
			"payload": {"subscription": {"entity": {"id": "sub_nope"}}},
		}
		self.assertEqual(post(unknown, event_id="evt_u")[0], "ignored")
		self.assertEqual(post(body=json.dumps([1]).encode(), event_id="evt_v")[0], "ignored")
		self.assertEqual(
			post(self.fake.event("order.paid", self.sub_id, START), event_id="evt_w")[0], "ignored"
		)

	def test_the_gateway_refuses_bad_calls_without_a_key(self):
		with self.assertRaises(GatewayError):
			self.gateway.create_subscription("", 3)
		with self.assertRaises(GatewayError) as caught:
			self.gateway.fetch_subscription("sub_missing")
		self.assertNotIn(WEBHOOK_SECRET, str(caught.exception))
