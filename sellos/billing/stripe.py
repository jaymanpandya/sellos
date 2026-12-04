"""The Stripe adapter (SOS-P6-15): the `Gateway` interface over Stripe's subscriptions API.

Built and tested against a fake Stripe (`sellos/tests/fake_stripe.py`), reached through the `transport` argument.
The default transport calls Stripe over HTTPS with the secret key from SellOS Settings and is only used for the
sandbox run (SOS-P6-15L). The key is read when a call is made and never appears in an error or a log.

A subscription is created with `payment_behavior=default_incomplete`: Stripe answers at once with the
subscription and a hosted invoice page where the customer pays and saves the card, which is the link returned
here. Stripe has no cycle count, so `total_count` is checked but Stripe renews until it is cancelled.
"""

import frappe

from sellos.billing.gateway import Gateway, GatewayError, GatewaySubscription

API_BASE = "https://api.stripe.com/v1"
TIMEOUT_SECONDS = 20


def settings_key() -> str:
	secret = frappe.get_doc("SellOS Settings").get_password("stripe_secret_key", raise_exception=False) or ""
	if not secret:
		raise GatewayError("Stripe is not connected. Add the secret key in the billing settings.")
	return secret


def flatten(payload: dict | None, prefix: str = "") -> dict:
	"""Stripe takes form fields: {"items": [{"price": "p"}]} becomes {"items[0][price]": "p"}."""
	flat: dict = {}
	for key, value in (payload or {}).items():
		name = f"{prefix}[{key}]" if prefix else str(key)
		if isinstance(value, dict):
			flat.update(flatten(value, name))
		elif isinstance(value, list):
			flat.update(flatten({str(i): v for i, v in enumerate(value)}, name))
		elif isinstance(value, bool):
			flat[name] = "true" if value else "false"
		elif value is not None:
			flat[name] = value
	return flat


def http_transport(method: str, path: str, payload: dict | None = None) -> dict:
	"""One call to Stripe. Raises GatewayError without echoing the key."""
	import requests

	secret = settings_key()
	try:
		response = requests.request(
			method,
			f"{API_BASE}{path}",
			params=flatten(payload) if method == "GET" else None,
			data=flatten(payload) if method != "GET" else None,
			auth=(secret, ""),
			timeout=TIMEOUT_SECONDS,
		)
	except requests.RequestException:
		raise GatewayError("Stripe could not be reached.") from None
	if response.status_code >= 400:
		raise GatewayError(f"Stripe refused the request ({response.status_code}).")
	return response.json()


def period_end(data: dict) -> int | None:
	"""Stripe moved the period end onto the subscription item in newer API versions."""
	if data.get("current_period_end"):
		return data["current_period_end"]
	items = ((data.get("items") or {}).get("data")) or []
	return items[0].get("current_period_end") if items else None


def to_subscription(data: dict) -> GatewaySubscription:
	items = ((data.get("items") or {}).get("data")) or []
	price = (items[0].get("price") or {}).get("id", "") if items else ""
	invoice = data.get("latest_invoice")
	return GatewaySubscription(
		id=data["id"],
		status=data["status"],
		plan_id=price,
		paid_count=0,
		current_end=period_end(data),
		short_url=invoice.get("hosted_invoice_url") if isinstance(invoice, dict) else None,
	)


class StripeGateway(Gateway):
	name = "Stripe"
	plan_field = "stripe_price_id"

	def __init__(self, transport=http_transport):
		self.transport = transport

	def create_subscription(self, plan_id, total_count, notes=None):
		if not plan_id or total_count < 1:
			raise GatewayError("A subscription needs a price and at least one billing cycle.")
		metadata = dict(notes or {})
		customer = self.transport("POST", "/customers", {"metadata": metadata})
		data = self.transport(
			"POST",
			"/subscriptions",
			{
				"customer": customer["id"],
				"items": [{"price": plan_id}],
				"payment_behavior": "default_incomplete",
				"expand": ["latest_invoice"],
				"metadata": metadata,
			},
		)
		return to_subscription(data)

	def cancel_subscription(self, subscription_id, at_cycle_end=False):
		if at_cycle_end:
			data = self.transport("POST", f"/subscriptions/{subscription_id}", {"cancel_at_period_end": True})
		else:
			data = self.transport("DELETE", f"/subscriptions/{subscription_id}")
		return to_subscription(data)

	def fetch_subscription(self, subscription_id):
		return to_subscription(self.transport("GET", f"/subscriptions/{subscription_id}"))
