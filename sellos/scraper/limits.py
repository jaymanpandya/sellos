"""The rate limits of a source (SOS-P6-08): jitter, caps, a quiet window and exponential backoff. Pure functions
and small helpers; the clock, the random source and sleeping are passed in, so a test never waits."""

import random
from datetime import datetime, time, timedelta

from frappe.utils import get_time

DEFAULT_DELAY = (6.0, 12.0)
MIN_DELAY_FLOOR = 3.0  # a company may slow a source down, never hammer it
BACKOFF_BASE = 30.0  # seconds; doubles on each 429 or 403
BACKOFF_CAP = 900.0
MAX_BACKOFFS = 3
SESSION_STALE = timedelta(hours=3)  # a session older than this crashed: its lock is taken over


def delay_range(source) -> tuple[float, float]:
	low = max(float(source.delay_min or DEFAULT_DELAY[0]), MIN_DELAY_FLOOR)
	high = max(float(source.delay_max or DEFAULT_DELAY[1]), low)
	return low, high


def next_delay(source, uniform=random.uniform) -> float:
	"""Seconds to wait before the next page load: random, inside the source's range."""
	low, high = delay_range(source)
	return uniform(low, high)


def backoff_seconds(attempt: int) -> float:
	"""30, 60, 120 ... seconds for attempt 0, 1, 2 ..., never more than the cap."""
	return min(BACKOFF_BASE * (2 ** max(attempt, 0)), BACKOFF_CAP)


def in_quiet_window(source, now: datetime) -> bool:
	"""True when the source's quiet window (no page loads) covers `now`. Both ends empty means no window."""
	if not (source.quiet_start and source.quiet_end):
		return False
	start, end = get_time(source.quiet_start), get_time(source.quiet_end)
	t = now.time()
	if start == end:
		return False
	return start <= t < end if start < end else (t >= start or t < end)


def quiet_ends(source, now: datetime) -> time:
	return get_time(source.quiet_end)


def pages_left(source, pages_this_run: int, today) -> tuple[int, str | None]:
	"""Page loads still allowed, and which cap is next ('run' or 'day')."""
	used_today = int(source.pages_today or 0) if source.pages_date == today else 0
	by_run = int(source.run_cap or 0) - pages_this_run
	by_day = int(source.day_cap or 0) - used_today - pages_this_run
	if by_run <= 0 and by_run <= by_day:
		return 0, "run"
	if by_day <= 0:
		return 0, "day"
	return min(by_run, by_day), None
