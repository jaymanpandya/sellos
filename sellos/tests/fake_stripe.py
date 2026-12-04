"""A fake Stripe for SOS-P6-15: the transport of `StripeGateway`, with the provider's state in the instance.

It never touches the network. `renew`, `fail_payment` and `event` move its state on and return the webhook body
Stripe would send, in Stripe's own shape, and `sign_header` signs a body as Stripe does (`t=` and `v1=`, HMAC
SHA256 of `<timestamp>.<body>`)."""

import hashlib
import hmac
import json
import time

WEBHOOK_SECRET = "fake-stripe-webhook-secret"
PERIOD_SECONDS = 30 * 24 * 3600
START = 1_800_000_000  # a fixed unix time for the events, so tests do not depend on the clock


def sign_header(body: bytes, secret: str = WEBHOOK_SECRET, stamp: int | None = None) -> str:
	stamp = int(time.time()) if stamp is None else stamp
	digest = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
	return f"t={stamp},v1={digest}"


class FakeStripe:
	def __init__(self):
		self.subscriptions: dict[str, dict] = {}
		self.calls: list[tuple[str, str]] = []
		self.customers = 0

	def __call__(self, method, path, payload=None):
		self.calls.append((method, path))
		if method == "POST" and path == "/customers":
			self.customers += 1
			return {"id": f"cus_fake{self.customers:04d}", "metadata": (payload or {}).get("metadata", {})}
		if method == "POST" and path == "/subscriptions":
			sub_id = f"sub_fake{len(self.subscriptions) + 1:04d}"
			self.subscriptions[sub_id] = {
				"id": sub_id,
				"customer": payload["customer"],
				"status": "incomplete",
				"cancel_at_period_end": False,
				"current_period_end": None,
				"items": {"data": [{"price": {"id": payload["items"][0]["price"]}}]},
				"latest_invoice": {
					"id": f"in_fake{sub_id[-4:]}",
					"hosted_invoice_url": f"https://stripe.example/{sub_id}",
				},
			}
			return json.loads(json.dumps(self.subscriptions[sub_id]))
		sub = self.subscriptions.get(path.strip("/").split("/")[1])
		if sub is None:
			from sellos.billing.gateway import GatewayError

			raise GatewayError("Stripe refused the request (404).")
		if method == "DELETE":
			sub["status"] = "canceled"
		elif method == "POST":
			sub["cancel_at_period_end"] = bool(payload.get("cancel_at_period_end"))
		return json.loads(json.dumps(sub))

	def _envelope(self, event_id, kind, at, obj):
		return {
			"id": event_id,
			"object": "event",
			"type": kind,
			"created": at,
			"data": {"object": obj},
		}

	def renew(self, sub_id, invoice_id, at=START, amount=4999_00, event_id=None):
		"""Stripe charges the subscription: its state moves on, and the invoice.paid body comes back."""
		sub = self.subscriptions[sub_id]
		sub["status"] = "active"
		sub["current_period_end"] = at + PERIOD_SECONDS
		invoice = {
			"id": invoice_id,
			"object": "invoice",
			"subscription": sub_id,
			"amount_paid": amount,
			"amount_due": amount,
			"currency": "usd",
			"billing_reason": "subscription_cycle",
			"status": "paid",
			"status_transitions": {"paid_at": at},
			"lines": {"data": [{"period": {"start": at, "end": at + PERIOD_SECONDS}}]},
		}
		return self._envelope(event_id or f"evt_{invoice_id}", "invoice.paid", at, invoice)

	def fail_payment(self, sub_id, invoice_id, at, attempt=1, amount=4999_00, event_id=None):
		self.subscriptions[sub_id]["status"] = "past_due"
		invoice = {
			"id": invoice_id,
			"object": "invoice",
			"parent": {"subscription_details": {"subscription": sub_id}},  # the newer API version's place
			"amount_due": amount,
			"attempt_count": attempt,
			"currency": "usd",
			"last_finalization_error": {"message": "Your card was declined."},
		}
		return self._envelope(
			event_id or f"evt_{invoice_id}_{attempt}", "invoice.payment_failed", at, invoice
		)

	def event(self, kind, sub_id, at, event_id=None):
		"""customer.subscription.updated or .deleted, carrying the subscription as it now is."""
		return self._envelope(
			event_id or f"evt_{kind}_{at}", kind, at, json.loads(json.dumps(self.subscriptions[sub_id]))
		)


def body_of(event: dict) -> bytes:
	return json.dumps(event, separators=(",", ":")).encode()
