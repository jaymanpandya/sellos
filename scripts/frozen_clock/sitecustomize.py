"""Freeze the clock for a test run (SOS-LOOP): time starts at SELLOS_FAKE_NOW (UTC, ISO) and then ticks.

SELLOS_FAKE_REAL is the real instant (epoch seconds) at which the run began, set once by the wrapper so a
child process (a tenant site made by bench) agrees with its parent on the fake time.
"""

import os
import sys
import time
from datetime import UTC, datetime, timedelta

fake = os.environ.get("SELLOS_FAKE_NOW")
if fake:
	sys.path.append(os.environ["SELLOS_FREEZEGUN_PATH"])
	from freezegun import freeze_time

	start = datetime.fromisoformat(fake).replace(tzinfo=UTC)
	real0 = float(os.environ["SELLOS_FAKE_REAL"])
	now = start + timedelta(seconds=time.time() - real0)
	freezer = freeze_time(now, tick=True)
	freezer.start()
