"""A fixture transport that answers each Index II search from the saved response its CTS number names
(SOS-P3-15). `scenarios` maps a `property_no` to a saved file `fixtures/legiscore/index2_<scenario>.json`
(default `normal`); the scenario `timeout` is a search that is still running whenever it is read. No test and
no loop run calls LegiScore: this answers from `sellos/intel/fixtures/legiscore/` only."""

import re

from sellos.intel.legiscore.client import FixtureTransport, _saved


class Index2Transport(FixtureTransport):
	def __init__(self, scenarios=None, default="normal"):
		super().__init__()
		self.scenarios = dict(scenarios or {})
		self.default = default
		self._count = 0

	def _note(self, method, path, headers, params, body):
		self.calls.append(
			{"method": method, "path": path, "headers": dict(headers), "params": params, "body": body}
		)

	def request(self, method, path, headers, params=None, body=None):
		if method == "POST" and path == "/search":
			self._note(method, path, headers, params, body)
			scenario = self.scenarios.get(str((body or {}).get("property_no", "")), self.default)
			self._count += 1
			return 200, {"data": {"id": f"srch_{scenario}_{self._count}", "status": "queued"}}
		match = re.fullmatch(r"/search/srch_([a-z_]+?)_\d+", path) if method == "GET" else None
		if match:
			self._note(method, path, headers, params, None)
			scenario = match.group(1)
			if scenario == "timeout":
				return 200, _saved("search_running")
			return 200, _saved(f"index2_{scenario}")
		return super().request(method, path, headers, params=params, body=body)
