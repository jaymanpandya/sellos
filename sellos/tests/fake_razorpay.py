"""A fake Razorpay for SOS-P6-03: the transport of `RazorpayGateway`, with the provider's state in the instance.

It never touches the network. `renew` and `fail_payment` move its state on and return the webhook body Razorpay
would send, in Razorpay's own shape, and `sign` signs a body as Razorpay does (HMAC SHA256, hex)."""

import hashlib
import hmac
import json

WEBHOOK_SECRET = "fake-razorpay-webhook-secret"
PERIOD_SECONDS = 30 * 24 * 3600
START = 1_800_000_000  # a fixed unix time, so tests do not depend on the clock


def sign(body: bytes, secret: str = WEBHOOK_SECRET) -> str:
	return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class FakeRazorpay:
	def __init__(self):
		self.subscriptions: dict[str, dict] = {}
		self.calls: list[tuple[str, str]] = []

	def __call__(self, method, path, payload=None):
		self.calls.append((method, path))
		if method == "POST" and path == "/subscriptions":
			sub_id = f"sub_fake{len(self.subscriptions) + 1:04d}"
			self.subscriptions[sub_id] = {
				"id": sub_id,
				"plan_id": payload["plan_id"],
				"status": "created",
				"paid_count": 0,
				"current_end": None,
				"short_url": f"https://rzp.example/{sub_id}",
			}
			return dict(self.subscriptions[sub_id])
		parts = path.strip("/").split("/")
		sub = self.subscriptions.get(parts[1]) if len(parts) > 1 else None
		if sub is None:
			raise_missing()
		if method == "POST" and parts[-1] == "cancel":
			sub["status"] = "cancelled"
		return dict(sub)

	def renew(self, sub_id, payment_id, at=START, amount=499900, method="card"):
		"""The provider charges the subscription: its state moves on, and the webhook body comes back."""
		sub = self.subscriptions[sub_id]
		sub["status"] = "active"
		sub["paid_count"] += 1
		sub["current_end"] = at + PERIOD_SECONDS
		return self.event(
			"subscription.charged",
			sub_id,
			at,
			payment={
				"id": payment_id,
				"amount": amount,
				"currency": "INR",
				"status": "captured",
				"method": method,
				"created_at": at,
			},
		)

	def fail_payment(self, sub_id, payment_id, at, amount=499900):
		sub = self.subscriptions[sub_id]
		sub["status"] = "pending"
		return self.event(
			"payment.failed",
			sub_id,
			at,
			payment={
				"id": payment_id,
				"amount": amount,
				"currency": "INR",
				"status": "failed",
				"method": "card",
				"error_description": "Your card was declined by the bank.",
				"created_at": at,
			},
		)

	def event(self, kind, sub_id, at, payment=None):
		sub = self.subscriptions[sub_id]
		payload = {"subscription": {"entity": {**sub, "current_start": at}}}
		if payment:
			payload["payment"] = {"entity": payment}
		return {
			"entity": "event",
			"account_id": "acc_fake",
			"event": kind,
			"contains": list(payload),
			"payload": payload,
			"created_at": at,
		}


def raise_missing():
	from sellos.billing.gateway import GatewayError

	raise GatewayError("Razorpay refused the request (404).")


def body_of(event: dict) -> bytes:
	return json.dumps(event, separators=(",", ":")).encode()
