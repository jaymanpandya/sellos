"""The payment gateway interface (SOS-P6-03).

Billing talks to a gateway only through `Gateway`. The Razorpay adapter (`razorpay.py`) is the first one and the
Stripe adapter (`stripe.py`, SOS-P6-15) the second; the tests use a fake behind the same interface
(`sellos/tests/fake_razorpay.py`, `sellos/tests/fake_stripe.py`). Amounts cross the interface in the smallest
unit of the currency (paise, cents), as the provider counts them. `gateway_for_country` routes a customer.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


class GatewayError(Exception):
	"""The provider refused a call or could not be reached. The message never holds a key."""


@dataclass(frozen=True)
class GatewaySubscription:
	id: str
	status: str  # the provider's own word: created, authenticated, active, pending, halted, cancelled, ...
	plan_id: str
	paid_count: int = 0
	current_end: int | None = None  # unix time the paid period ends
	short_url: str | None = None  # where the customer authorises the mandate


class Gateway(ABC):
	name: str
	plan_field: str = "gateway_plan_id"  # the Plan field that holds this provider's plan or price id

	@abstractmethod
	def create_subscription(
		self, plan_id: str, total_count: int, notes: dict | None = None
	) -> GatewaySubscription:
		"""Start a recurring subscription on a provider plan, for `total_count` billing cycles."""

	@abstractmethod
	def cancel_subscription(self, subscription_id: str, at_cycle_end: bool = False) -> GatewaySubscription:
		"""Cancel now, or when the paid period ends."""

	@abstractmethod
	def fetch_subscription(self, subscription_id: str) -> GatewaySubscription:
		"""The provider's current view of the subscription."""


INDIA = "India"


def gateway_name_for_country(country: str | None) -> str:
	"""India is billed through Razorpay and every other country through Stripe (SOS-P6-15). A customer with
	no country is Indian, as every company is until it says otherwise."""
	return "Razorpay" if not country or country.strip().lower() in (INDIA.lower(), "in") else "Stripe"


def gateway_for_country(country: str | None, gateways: dict[str, "Gateway"]) -> "Gateway":
	"""The gateway out of `gateways` (name -> adapter) that bills a customer in `country`."""
	name = gateway_name_for_country(country)
	try:
		return gateways[name]
	except KeyError:
		raise GatewayError(f"{name} is not set up.") from None
