"""SOS-P6-15: the Stripe adapter, behind the gateway interface, against a fake Stripe. Creation, renewal,
failure, cancellation, a replayed webhook, the webhook's refusals, and routing a customer by country."""

from datetime import UTC, datetime

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from sellos.billing import stripe_webhook, subscriptions
from sellos.billing.gateway import Gateway, GatewayError, gateway_for_country, gateway_name_for_country
from sellos.billing.razorpay import RazorpayGateway
from sellos.billing.stripe import StripeGateway, flatten
from sellos.tests.fake_razorpay import FakeRazorpay
from sellos.tests.fake_stripe import PERIOD_SECONDS, START, WEBHOOK_SECRET, FakeStripe, body_of, sign_header

PATH = "/api/method/sellos.billing.stripe_webhook.stripe_event"


def day(unix):
	return datetime.fromtimestamp(unix, UTC).date()


def post(event=None, body=None, secret=WEBHOOK_SECRET, header=None):
	"""Call the webhook as Stripe does: a signed JSON post, as a guest."""
	body = body if body is not None else body_of(event)
	headers = {"Content-Type": "application/json"}
	if header is not False:
		headers["Stripe-Signature"] = header or sign_header(body, secret)
	builder = EnvironBuilder(
		method="POST", path=PATH, base_url="https://control.example", data=body, headers=headers
	)
	frappe.local.request = Request(builder.get_environ())
	frappe.local.response = frappe._dict()
	frappe.set_user("Guest")
	try:
		answer = stripe_webhook.stripe_event()
	finally:
		frappe.set_user("Administrator")
	return answer, frappe.local.response.get("http_status_code")


class TestStripeRecurring(IntegrationTestCase):
	"""SOS-P6-15: a subscription renews, webhooks update it idempotently, failures are recorded."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		frappe.cache.delete_keys("sellos_webhook_rate")
		settings = frappe.get_doc("SellOS Settings")
		settings.stripe_webhook_secret = WEBHOOK_SECRET
		settings.save(ignore_permissions=True)
		self.fake = FakeStripe()
		self.gateway = StripeGateway(transport=self.fake)
		plan = frappe.get_doc(
			{
				"doctype": "Plan",
				"plan_name": "P615 Growth",
				"max_users": 5,
				"monthly_price": 4999,
				"stripe_price_id": "price_fake_growth",
			}
		).insert()
		tenant = frappe.get_doc(
			{
				"doctype": "Tenant",
				"tenant_id": "p615acme",
				"company_name": "P615 Acme Realty",
				"admin_email": "owner-p615acme@example.com",
				"billing_country": "Australia",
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
			"Payment", filters={"reference": ["like", "in_%"]}, fields=["amount", "method", "reference"]
		)

	def counts(self, *doctypes):
		return {d: frappe.db.count(d) for d in doctypes}

	def test_the_adapter_is_a_gateway_and_creates_a_subscription(self):
		self.assertIsInstance(self.gateway, Gateway)
		doc = self.reload()
		self.assertEqual((doc.gateway, doc.gateway_status), ("Stripe", "incomplete"))
		self.assertTrue(self.sub_id.startswith("sub_fake"))
		self.assertTrue(self.link.startswith("https://"))
		self.assertEqual(self.fake.calls, [("POST", "/customers"), ("POST", "/subscriptions")])
		with self.assertRaises(frappe.ValidationError):
			subscriptions.start_subscription(self.subscription.name, self.gateway)

	def test_a_plan_without_a_stripe_price_is_refused(self):
		frappe.db.set_value("Plan", self.subscription.plan, "stripe_price_id", "")
		frappe.db.set_value("Subscription", self.subscription.name, "gateway_subscription_id", "")
		with self.assertRaises(frappe.ValidationError):
			subscriptions.start_subscription(self.subscription.name, self.gateway)

	def test_a_subscription_renews_with_an_invoice_and_a_payment(self):
		self.assertEqual(post(self.fake.renew(self.sub_id, "in_1", at=START))[0], "ok")
		doc = self.reload()
		self.assertEqual(doc.status, "Active")
		self.assertEqual(str(doc.current_period_end), str(day(START + PERIOD_SECONDS)))
		self.assertEqual(self.payments(), [{"amount": 4999.0, "method": "Card", "reference": "in_1"}])
		invoice = frappe.get_all(
			"Invoice", filters={"subscription": doc.name}, fields=["status", "total", "amount_paid"]
		)
		self.assertEqual(invoice, [{"status": "Paid", "total": 4999.0, "amount_paid": 4999.0}])
		self.assertEqual(post(self.fake.renew(self.sub_id, "in_2", at=START + PERIOD_SECONDS))[0], "ok")
		self.assertEqual(len(self.payments()), 2)
		self.assertEqual(str(self.reload().current_period_end), str(day(START + 2 * PERIOD_SECONDS)))

	def test_a_replayed_webhook_changes_nothing(self):
		event = self.fake.renew(self.sub_id, "in_1")
		self.assertEqual(post(event)[0], "ok")
		before = self.counts("Invoice", "Payment", "Webhook Event")
		self.assertEqual(post(event)[0], "ignored")
		self.assertEqual(self.counts("Invoice", "Payment", "Webhook Event"), before)
		# the same invoice delivered under a new event id is also recorded once
		again = self.fake.renew(self.sub_id, "in_1", event_id="evt_other")
		self.assertEqual(post(again)[0], "ok")
		self.assertEqual(self.counts("Invoice", "Payment"), {k: before[k] for k in ("Invoice", "Payment")})

	def test_a_failed_payment_is_recorded_and_a_retry_recovers(self):
		self.assertEqual(post(self.fake.fail_payment(self.sub_id, "in_bad", at=START))[0], "ok")
		self.assertEqual(self.reload().status, "Past due")
		failures = frappe.get_all(
			"Payment Failure",
			filters={"subscription": self.subscription.name},
			fields=["gateway_payment_id", "amount", "reason"],
		)
		self.assertEqual(
			failures,
			[{"gateway_payment_id": "in_bad:1", "amount": 4999.0, "reason": "Your card was declined."}],
		)
		self.assertEqual(frappe.db.count("Payment", {"reference": "in_bad"}), 0)
		# Stripe's second attempt at the same invoice is a second failure, not a duplicate
		self.assertEqual(
			post(self.fake.fail_payment(self.sub_id, "in_bad", at=START + 10, attempt=2))[0], "ok"
		)
		self.assertEqual(frappe.db.count("Payment Failure", {"subscription": self.subscription.name}), 2)
		self.assertEqual(post(self.fake.renew(self.sub_id, "in_bad", at=START + 100))[0], "ok")
		self.assertEqual(self.reload().status, "Active")

	def test_an_out_of_order_event_is_ignored(self):
		self.assertEqual(post(self.fake.renew(self.sub_id, "in_1", at=START + 500))[0], "ok")
		earlier = self.fake.fail_payment(self.sub_id, "in_old", at=START + 100)
		self.assertEqual(post(earlier)[0], "ignored")
		self.assertEqual((self.reload().status, frappe.db.count("Payment Failure")), ("Active", 0))

	def test_subscription_events_update_the_status(self):
		self.fake.subscriptions[self.sub_id]["status"] = "past_due"
		updated = self.fake.event("customer.subscription.updated", self.sub_id, START)
		self.assertEqual(post(updated)[0], "ok")
		doc = self.reload()
		self.assertEqual((doc.status, doc.gateway_status), ("Past due", "past_due"))
		# an incomplete subscription says nothing new
		self.fake.subscriptions[self.sub_id]["status"] = "incomplete"
		incomplete = self.fake.event("customer.subscription.updated", self.sub_id, START + 5)
		self.assertEqual(post(incomplete)[0], "ignored")
		self.assertEqual(self.reload().status, "Past due")

	def test_cancellation_through_the_gateway_and_the_webhook(self):
		subscriptions.cancel_subscription(self.subscription.name, self.gateway, at_cycle_end=True)
		self.assertEqual(self.fake.calls[-1], ("POST", f"/subscriptions/{self.sub_id}"))
		self.assertTrue(self.fake.subscriptions[self.sub_id]["cancel_at_period_end"])
		self.assertEqual(self.reload().status, "Trial")  # until Stripe says it is over
		self.fake.subscriptions[self.sub_id]["status"] = "canceled"
		deleted = self.fake.event("customer.subscription.deleted", self.sub_id, START + 10)
		self.assertEqual(post(deleted)[0], "ok")
		doc = self.reload()
		self.assertEqual((doc.status, doc.gateway_status), ("Cancelled", "canceled"))
		self.assertTrue(doc.cancelled_on)
		# a late renewal never reopens it
		self.assertEqual(post(self.fake.renew(self.sub_id, "in_9", at=START + 20))[0], "ignored")
		self.assertEqual(self.reload().status, "Cancelled")

	def test_cancel_now_marks_the_record_cancelled(self):
		subscriptions.cancel_subscription(self.subscription.name, self.gateway)
		self.assertEqual(self.fake.calls[-1], ("DELETE", f"/subscriptions/{self.sub_id}"))
		self.assertEqual(self.reload().status, "Cancelled")
		self.assertEqual(self.fake.subscriptions[self.sub_id]["status"], "canceled")

	def test_the_webhook_refuses_a_bad_or_stale_signature_without_writing(self):
		event = self.fake.renew(self.sub_id, "in_1")
		body = body_of(event)
		before = self.counts("Invoice", "Payment", "Webhook Event")
		stale = sign_header(body, stamp=1_000_000_000)
		for kwargs in (
			{"secret": "wrong-secret"},
			{"header": False},
			{"header": "t=1,v1=00"},
			{"header": stale},
		):
			self.assertEqual(post(event, **kwargs), ("refused", 403))
		self.assertEqual(self.counts("Invoice", "Payment", "Webhook Event"), before)
		self.assertEqual(self.reload().status, "Trial")

	def test_the_webhook_refuses_without_a_saved_secret(self):
		settings = frappe.get_doc("SellOS Settings")
		settings.stripe_webhook_secret = ""
		settings.save(ignore_permissions=True)
		self.assertEqual(post(self.fake.renew(self.sub_id, "in_1")), ("refused", 403))

	def test_an_oversized_body_is_refused(self):
		body = b"{" + b" " * stripe_webhook.MAX_BODY_BYTES + b"}"
		self.assertEqual(post(body=body), ("too large", 413))
		self.assertEqual(frappe.db.count("Payment"), 0)

	def test_the_webhook_is_rate_limited_per_tenant(self):
		answers = [
			post(self.fake.event("customer.subscription.updated", self.sub_id, START, event_id=f"evt_{n}"))[1]
			for n in range(stripe_webhook.REQUESTS_PER_MINUTE + 1)
		]
		self.assertEqual(answers.count(429), 1)
		self.assertEqual(answers[-1], 429)

	def test_an_unknown_subscription_or_event_is_ignored(self):
		unknown = self.fake.renew(self.sub_id, "in_1")
		unknown["data"]["object"]["subscription"] = "sub_nope"
		self.assertEqual(post(unknown)[0], "ignored")
		self.assertEqual(post(body=b"[1]")[0], "ignored")
		other = self.fake.event("charge.refunded", self.sub_id, START, event_id="evt_w")
		self.assertEqual(post(other)[0], "ignored")
		self.assertEqual(frappe.db.count("Payment", {"reference": "in_1"}), 0)

	def test_the_gateway_refuses_bad_calls_without_a_key(self):
		with self.assertRaises(GatewayError):
			self.gateway.create_subscription("", 3)
		with self.assertRaises(GatewayError) as caught:
			self.gateway.fetch_subscription("sub_missing")
		self.assertNotIn(WEBHOOK_SECRET, str(caught.exception))
		self.assertEqual(
			flatten({"items": [{"price": "p"}], "expand": ["latest_invoice"], "x": True}),
			{"items[0][price]": "p", "expand[0]": "latest_invoice", "x": "true"},
		)


class TestGatewayRouting(IntegrationTestCase):
	"""SOS-P6-15: a customer is routed to Stripe or Razorpay by country."""

	def test_india_and_unknown_go_to_razorpay_and_the_rest_to_stripe(self):
		for country in ("India", "india", " IN ", "", None):
			self.assertEqual(gateway_name_for_country(country), "Razorpay", country)
		for country in ("Australia", "United Arab Emirates", "United States"):
			self.assertEqual(gateway_name_for_country(country), "Stripe", country)

	def test_a_country_picks_the_adapter(self):
		razorpay, stripe = RazorpayGateway(transport=FakeRazorpay()), StripeGateway(transport=FakeStripe())
		gateways = {"Razorpay": razorpay, "Stripe": stripe}
		self.assertIs(gateway_for_country("India", gateways), razorpay)
		self.assertIs(gateway_for_country("Australia", gateways), stripe)
		with self.assertRaises(GatewayError):
			gateway_for_country("Australia", {"Razorpay": razorpay})
