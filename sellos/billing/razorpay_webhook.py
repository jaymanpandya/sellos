"""Razorpay's events (SOS-P6-03): a registered provider webhook (sellos.access.webhooks).

Razorpay calls this with no SellOS user when a subscription is activated, charged (a renewal), pending, halted,
cancelled or completed, and when a payment fails. The shared checks (body cap, rate limit per tenant, secret
before any write, replay) are in `sellos.access.webhooks`. Razorpay signs the raw body with the webhook secret
(HMAC SHA256, hex, header `X-Razorpay-Signature`) and sends a unique id in `X-Razorpay-Event-Id`. The tenant is the
site the request arrives on. Billing lives on the control site, so this is the control site's webhook.
"""

import hashlib
import hmac
import json

from sellos.access.webhooks import WebhookRequest, provider_webhook
from sellos.billing import subscriptions

PROVIDER = "razorpay"
SECRET_SETTING = "SellOS Settings.razorpay_webhook_secret"
MAX_BODY_BYTES = 256 * 1024
REQUESTS_PER_MINUTE = 120


def verify_signature(request: WebhookRequest, secret: str) -> str | None:
	"""The replay key (Razorpay's event id) when the signature of the raw body is right, else None."""
	sent = request.headers.get("x-razorpay-signature", "")
	expected = hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest()
	if not sent or not hmac.compare_digest(sent.encode(), expected.encode()):
		return None
	return request.headers.get("x-razorpay-event-id") or hashlib.sha256(request.body).hexdigest()


@provider_webhook(
	provider=PROVIDER,
	signature=verify_signature,
	replay=(
		"Razorpay's event id is remembered per tenant in Webhook Event, so a redelivered event changes nothing, and "
		"a payment id already recorded is never recorded twice. An event older than the last one applied to a "
		"subscription is ignored, and a cancelled subscription ignores everything but its own cancellation."
	),
	max_body_bytes=MAX_BODY_BYTES,
	rate_limit_per_tenant=REQUESTS_PER_MINUTE,
	secret_setting=SECRET_SETTING,
)
def razorpay_event(request: WebhookRequest):
	"""A subscription's progress, its renewals and its failed payments."""
	try:
		event = json.loads(request.body)
	except ValueError:
		return "ignored"
	if not isinstance(event, dict):
		return "ignored"
	return subscriptions.apply_event(event)
