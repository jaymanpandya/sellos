"""Recurring payments on a gateway (SOS-P6-03): start and cancel a Subscription, and apply the gateway's events.

The records are SOS-P6-01's (Subscription, Invoice, Payment) plus Payment Failure. A gateway event moves a
Subscription forward only: an event older than the last one applied is ignored, and a cancelled subscription
ignores everything else. A replayed event is stopped earlier, by the webhook's replay key
(`sellos.access.webhooks`), and the payment id makes a second delivery of the same charge harmless even
under a different event id.
"""

from datetime import UTC, datetime

import frappe
from frappe import _
from frappe.utils import flt, getdate

from sellos.billing.gateway import Gateway

CYCLES = {"Monthly": 120, "Yearly": 10}  # billing cycles asked of the provider; it renews until then
METHODS = {"card": "Card", "upi": "UPI"}
# provider event -> the status a Subscription takes
STATUS_OF_EVENT = {
	"subscription.activated": "Active",
	"subscription.charged": "Active",
	"subscription.pending": "Past due",
	"subscription.halted": "Past due",
	"payment.failed": "Past due",
	"subscription.cancelled": "Cancelled",
	"subscription.completed": "Cancelled",
}


def start_subscription(subscription: str, gateway: Gateway):
	"""Create the recurring subscription at the gateway and remember its id. Returns the customer's
	authorisation link. A subscription that is already linked is refused."""
	doc = frappe.get_doc("Subscription", subscription)
	if doc.gateway_subscription_id:
		frappe.throw(_("{0} is already set up for automatic payments.").format(doc.name))
	plan_id = frappe.db.get_value("Plan", doc.plan, "gateway_plan_id")
	if not plan_id:
		frappe.throw(_("Plan {0} has no Razorpay plan id.").format(doc.plan))
	created = gateway.create_subscription(plan_id, CYCLES[doc.billing_cycle], {"subscription": doc.name})
	doc.update(
		{"gateway": gateway.name, "gateway_subscription_id": created.id, "gateway_status": created.status}
	)
	doc.save(ignore_permissions=True)
	return created.short_url


def cancel_subscription(subscription: str, gateway: Gateway, at_cycle_end: bool = False):
	"""Cancel at the gateway. Cancelled now: the record is Cancelled. At the cycle end: it stays Active until
	the provider's cancelled event arrives."""
	doc = frappe.get_doc("Subscription", subscription)
	if not doc.gateway_subscription_id:
		frappe.throw(_("{0} is not set up for automatic payments.").format(doc.name))
	cancelled = gateway.cancel_subscription(doc.gateway_subscription_id, at_cycle_end)
	doc.gateway_status = cancelled.status
	if not at_cycle_end:
		doc.status = "Cancelled"
	doc.save(ignore_permissions=True)


def _utc(unix: int) -> datetime:
	return datetime.fromtimestamp(unix, UTC).replace(tzinfo=None)


def _unix(moment) -> int:
	return int(frappe.utils.get_datetime(moment).replace(tzinfo=UTC).timestamp())


def _entity(event: dict, name: str) -> dict | None:
	entity = ((event.get("payload") or {}).get(name) or {}).get("entity")
	return entity if isinstance(entity, dict) else None


def apply_event(event: dict) -> str:
	"""Apply one verified Razorpay event. Returns a short word for the webhook's answer."""
	kind = event.get("event")
	status = STATUS_OF_EVENT.get(kind)
	remote = _entity(event, "subscription")
	at = event.get("created_at")
	if not status or not remote or not isinstance(at, int):
		return "ignored"
	name = frappe.db.get_value("Subscription", {"gateway_subscription_id": remote.get("id")})
	if not name:
		return "ignored"
	doc = frappe.get_doc("Subscription", name)
	if doc.last_event_at and at < _unix(doc.last_event_at):
		return "ignored"  # a late event never undoes a later one
	if doc.status == "Cancelled" and status != "Cancelled":
		return "ignored"

	payment = _entity(event, "payment")
	if kind == "subscription.charged" and payment:
		_record_charge(doc, remote, payment)
	elif kind == "payment.failed" and payment:
		_record_failure(doc, payment, at)
	doc.status = status
	doc.gateway_status = remote.get("status")
	doc.last_event_at = _utc(at)
	doc.save(ignore_permissions=True)
	return "ok"


def _rupees(paise) -> float:
	return flt(paise) / 100


def _record_charge(doc, remote: dict, payment: dict):
	"""Renewal: move the period on, issue the invoice for it and take the payment against it."""
	paid_on = getdate(_utc(payment.get("created_at") or remote.get("current_start") or 0))
	if remote.get("current_end"):
		doc.current_period_end = getdate(_utc(remote["current_end"]))
	if frappe.db.exists("Payment", {"reference": payment["id"]}):
		return
	amount = _rupees(payment.get("amount"))
	invoice = frappe.get_doc(
		{
			"doctype": "Invoice",
			"subscription": doc.name,
			"status": "Issued",
			"invoice_date": paid_on,
			"due_date": paid_on,
			"period_start": getdate(_utc(remote["current_start"]))
			if remote.get("current_start")
			else paid_on,
			"period_end": doc.current_period_end or paid_on,
			"amount": amount,
		}
	).insert(ignore_permissions=True)
	frappe.get_doc(
		{
			"doctype": "Payment",
			"invoice": invoice.name,
			"amount": amount,
			"paid_on": paid_on,
			"method": METHODS.get(payment.get("method"), "Other"),
			"reference": payment["id"],
		}
	).insert(ignore_permissions=True)


def _record_failure(doc, payment: dict, at: int):
	if frappe.db.exists("Payment Failure", {"gateway_payment_id": payment["id"]}):
		return
	frappe.get_doc(
		{
			"doctype": "Payment Failure",
			"subscription": doc.name,
			"tenant": doc.tenant,
			"gateway_payment_id": payment["id"],
			"amount": _rupees(payment.get("amount")),
			"failed_on": _utc(at),
			"reason": (payment.get("error_description") or payment.get("error_code") or "")[:500],
		}
	).insert(ignore_permissions=True)
