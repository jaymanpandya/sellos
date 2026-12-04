"""Stripe's events (SOS-P6-15): a registered provider webhook (sellos.access.webhooks).

Stripe calls this with no SellOS user when an invoice is paid (a renewal), a payment fails, or a subscription is
updated or deleted. The shared checks (body cap, rate limit per tenant, secret before any write, replay) are in
`sellos.access.webhooks`. Stripe signs `<timestamp>.<raw body>` with the endpoint's signing secret (HMAC SHA256,
hex) and sends `t=<timestamp>,v1=<signature>` in `Stripe-Signature`; a timestamp more than five minutes from now
is refused, which stops an old capture being sent again. Its event id (`evt_...`) is the replay key. The tenant is
the site the request arrives on. Billing lives on the control site, so this is the control site's webhook.
"""

import hashlib
import hmac
import json
import time

from sellos.access.webhooks import WebhookRequest, provider_webhook
from sellos.billing import subscriptions

PROVIDER = "stripe"
SECRET_SETTING = "SellOS Settings.stripe_webhook_secret"
MAX_BODY_BYTES = 256 * 1024
REQUESTS_PER_MINUTE = 120
TOLERANCE_SECONDS = 300

# the status a Subscription takes for Stripe's own word; `incomplete` (the customer has not paid yet) changes nothing
STATUS_OF_STRIPE = {
	"active": "Active",
	"trialing": "Trial",
	"past_due": "Past due",
	"unpaid": "Past due",
	"canceled": "Cancelled",
	"incomplete_expired": "Cancelled",
}


def verify_signature(request: WebhookRequest, secret: str) -> str | None:
	"""The replay key (Stripe's event id) when the signature of the raw body is right and fresh, else None."""
	parts = {}
	for item in request.headers.get("stripe-signature", "").split(","):
		key, _sep, value = item.strip().partition("=")
		parts.setdefault(key, []).append(value)
	try:
		stamp = int(parts.get("t", [""])[0])
	except ValueError:
		return None
	if abs(time.time() - stamp) > TOLERANCE_SECONDS:
		return None
	signed = f"{stamp}.".encode() + request.body
	expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
	if not any(hmac.compare_digest(sent.encode(), expected.encode()) for sent in parts.get("v1", []) if sent):
		return None
	try:
		event_id = json.loads(request.body).get("id")
	except (ValueError, AttributeError):
		event_id = None
	return event_id if isinstance(event_id, str) and event_id else hashlib.sha256(request.body).hexdigest()


def _subscription_id(invoice: dict):
	"""Older API versions put it on the invoice, newer ones under `parent`."""
	found = invoice.get("subscription")
	if not found:
		found = (((invoice.get("parent") or {}).get("subscription_details")) or {}).get("subscription")
	return found if isinstance(found, str) else None


def apply_event(event: dict) -> str:
	"""Apply one verified Stripe event. Returns a short word for the webhook's answer."""
	kind = event.get("type")
	at = event.get("created")
	obj = ((event.get("data") or {}).get("object")) or {}
	if not isinstance(obj, dict) or not isinstance(at, int):
		return "ignored"

	if kind == "invoice.paid":
		paid = obj.get("amount_paid") or 0
		period = (((obj.get("lines") or {}).get("data")) or [{}])[0].get("period") or {}
		charge = (
			{
				"id": obj.get("id"),
				"amount": paid,
				"method": "Card",
				"paid_at": ((obj.get("status_transitions") or {}).get("paid_at")) or at,
				"period_start": period.get("start"),
				"period_end": period.get("end"),
			}
			if paid and obj.get("id")
			else None
		)
		return subscriptions.apply_gateway_event(_subscription_id(obj), "Active", at, "active", charge)
	if kind == "invoice.payment_failed" and obj.get("id"):
		failure = {
			"id": f"{obj['id']}:{obj.get('attempt_count') or 1}",  # Stripe retries one invoice several times
			"amount": obj.get("amount_due"),
			"reason": ((obj.get("last_finalization_error") or {}).get("message")) or "The payment failed.",
		}
		return subscriptions.apply_gateway_event(
			_subscription_id(obj), "Past due", at, "past_due", failure=failure
		)
	if kind in ("customer.subscription.updated", "customer.subscription.deleted"):
		word = "canceled" if kind.endswith("deleted") else obj.get("status")
		status = STATUS_OF_STRIPE.get(word)
		if status:
			return subscriptions.apply_gateway_event(obj.get("id"), status, at, word)
	return "ignored"


@provider_webhook(
	provider=PROVIDER,
	signature=verify_signature,
	replay=(
		"Stripe's event id is remembered per tenant in Webhook Event, so a redelivered event changes nothing, and "
		"an invoice already recorded is never recorded twice. A signature older than five minutes is refused. An "
		"event older than the last one applied to a subscription is ignored, and a cancelled subscription ignores "
		"everything but its own cancellation."
	),
	max_body_bytes=MAX_BODY_BYTES,
	rate_limit_per_tenant=REQUESTS_PER_MINUTE,
	secret_setting=SECRET_SETTING,
)
def stripe_event(request: WebhookRequest):
	"""A subscription's progress, its renewals and its failed payments."""
	try:
		event = json.loads(request.body)
	except ValueError:
		return "ignored"
	if not isinstance(event, dict):
		return "ignored"
	return apply_event(event)
