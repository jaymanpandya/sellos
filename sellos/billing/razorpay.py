"""The Razorpay adapter (SOS-P6-03): the `Gateway` interface over Razorpay's subscriptions API.

It is built and tested against a fake Razorpay (`sellos/tests/fake_razorpay.py`), reached through the `transport`
argument. The default transport calls Razorpay over HTTPS with the company's key id and key secret from SellOS
Settings, and is only used for the live test (SOS-P6-03L). The key secret is read when a call is made and never
appears in an error or a log.
"""

import frappe

from sellos.billing.gateway import Gateway, GatewayError, GatewaySubscription

API_BASE = "https://api.razorpay.com/v1"
TIMEOUT_SECONDS = 20


def settings_keys() -> tuple[str, str]:
	settings = frappe.get_doc("SellOS Settings")
	key_id = settings.get("razorpay_key_id") or ""
	secret = settings.get_password("razorpay_key_secret", raise_exception=False) or ""
	if not key_id or not secret:
		raise GatewayError(
			"Razorpay is not connected. Add the key id and key secret in the billing settings."
		)
	return key_id, secret


def http_transport(method: str, path: str, payload: dict | None = None) -> dict:
	"""One call to Razorpay. Raises GatewayError without echoing the key."""
	import requests

	key_id, secret = settings_keys()
	try:
		response = requests.request(
			method, f"{API_BASE}{path}", json=payload, auth=(key_id, secret), timeout=TIMEOUT_SECONDS
		)
	except requests.RequestException:
		raise GatewayError("Razorpay could not be reached.") from None
	if response.status_code >= 400:
		raise GatewayError(f"Razorpay refused the request ({response.status_code}).")
	return response.json()


def to_subscription(data: dict) -> GatewaySubscription:
	return GatewaySubscription(
		id=data["id"],
		status=data["status"],
		plan_id=data.get("plan_id", ""),
		paid_count=int(data.get("paid_count") or 0),
		current_end=data.get("current_end"),
		short_url=data.get("short_url"),
	)


class RazorpayGateway(Gateway):
	name = "Razorpay"

	def __init__(self, transport=http_transport):
		self.transport = transport

	def create_subscription(self, plan_id, total_count, notes=None):
		if not plan_id or total_count < 1:
			raise GatewayError("A subscription needs a plan and at least one billing cycle.")
		data = self.transport(
			"POST",
			"/subscriptions",
			{"plan_id": plan_id, "total_count": total_count, "customer_notify": 1, "notes": notes or {}},
		)
		return to_subscription(data)

	def cancel_subscription(self, subscription_id, at_cycle_end=False):
		data = self.transport(
			"POST", f"/subscriptions/{subscription_id}/cancel", {"cancel_at_cycle_end": int(at_cycle_end)}
		)
		return to_subscription(data)

	def fetch_subscription(self, subscription_id):
		return to_subscription(self.transport("GET", f"/subscriptions/{subscription_id}"))
