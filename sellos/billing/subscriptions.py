"""Recurring payments on a gateway (SOS-P6-03, SOS-P6-15): start and cancel a Subscription, and apply the gateway's
events, Razorpay's or Stripe's.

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
	plan_id = frappe.db.get_value("Plan", doc.plan, gateway.plan_field)
	if not plan_id:
		frappe.throw(_("Plan {0} has no {1} plan id.").format(doc.plan, gateway.name))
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
	payment = _entity(event, "payment")
	charge = failure = None
	if kind == "subscription.charged" and payment:
		charge = {
			"id": payment["id"],
			"amount": payment.get("amount"),
			"method": METHODS.get(payment.get("method"), "Other"),
			"paid_at": payment.get("created_at") or remote.get("current_start") or 0,
			"period_start": remote.get("current_start"),
			"period_end": remote.get("current_end"),
		}
	elif kind == "payment.failed" and payment:
		failure = {
			"id": payment["id"],
			"amount": payment.get("amount"),
			"reason": payment.get("error_description") or payment.get("error_code") or "",
		}
	return apply_gateway_event(remote.get("id"), status, at, remote.get("status"), charge, failure)


def apply_gateway_event(
	remote_id, status: str, at: int, remote_status, charge: dict | None = None, failure: dict | None = None
) -> str:
	"""The provider independent part: move the Subscription that holds `remote_id` to `status`.

	`charge` is a renewal (id, amount in the smallest unit, method, paid_at, period_start and period_end as unix
	times) and `failure` a failed payment (id, amount, reason). Both are recorded once per id."""
	name = frappe.db.get_value("Subscription", {"gateway_subscription_id": remote_id}) if remote_id else None
	if not name:
		return "ignored"
	doc = frappe.get_doc("Subscription", name)
	if doc.last_event_at and at < _unix(doc.last_event_at):
		return "ignored"  # a late event never undoes a later one
	if doc.status == "Cancelled" and status != "Cancelled":
		return "ignored"

	if charge:
		_record_charge(doc, charge)
	elif failure:
		_record_failure(doc, failure, at)
	doc.status = status
	doc.gateway_status = remote_status
	doc.last_event_at = _utc(at)
	doc.save(ignore_permissions=True)
	return "ok"


def _rupees(paise) -> float:  # the smallest unit of a two decimal currency (paise, cents)
	return flt(paise) / 100


def _record_charge(doc, charge: dict):
	"""Renewal: move the period on, issue the invoice for it and take the payment against it."""
	paid_on = getdate(_utc(charge.get("paid_at") or 0))
	if charge.get("period_end"):
		doc.current_period_end = getdate(_utc(charge["period_end"]))
	if frappe.db.exists("Payment", {"reference": charge["id"]}):
		return
	amount = _rupees(charge.get("amount"))
	invoice = frappe.get_doc(
		{
			"doctype": "Invoice",
			"subscription": doc.name,
			"status": "Issued",
			"invoice_date": paid_on,
			"due_date": paid_on,
			"period_start": getdate(_utc(charge["period_start"])) if charge.get("period_start") else paid_on,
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
			"method": charge.get("method") or "Other",
			"reference": charge["id"],
		}
	).insert(ignore_permissions=True)


def _record_failure(doc, failure: dict, at: int):
	if frappe.db.exists("Payment Failure", {"gateway_payment_id": failure["id"]}):
		return
	frappe.get_doc(
		{
			"doctype": "Payment Failure",
			"subscription": doc.name,
			"tenant": doc.tenant,
			"gateway_payment_id": failure["id"],
			"amount": _rupees(failure.get("amount")),
			"failed_on": _utc(at),
			"reason": (failure.get("reason") or "")[:500],
		}
	).insert(ignore_permissions=True)
