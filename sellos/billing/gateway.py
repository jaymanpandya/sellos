"""The payment gateway interface (SOS-P6-03).

Billing talks to a gateway only through `Gateway`. The Razorpay adapter (`razorpay.py`) is the first one; the
tests use a fake behind the same interface (`sellos/tests/fake_razorpay.py`). Amounts cross the interface in the
smallest unit of the currency (paise), as the provider counts them.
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
