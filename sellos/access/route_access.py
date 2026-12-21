"""The page guard of the web app, derived from the permission matrix (SOS-AGENT-1).

`frontend/src/routeGates.js` names the method each page loads its data with. This module reads those names,
looks each one up in `sellos.access.matrix.MATRIX` and writes `frontend/src/routeAccess.js`: the roles the matrix
gives each gated method. The router then refuses a page to any role the matrix refuses its method, so a page
and its methods cannot disagree. `test_route_access.py` fails the build when the generated file is stale, when a
route has no gate entry, or when a gate names a method the matrix does not know.

Regenerate with `bench --site SITE execute sellos.access.route_access.write` (or run the test, which prints the
difference).
"""

import json
import re
from pathlib import Path

from sellos.access.matrix import MATRIX

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"
GATES_FILE = FRONTEND / "routeGates.js"
ACCESS_FILE = FRONTEND / "routeAccess.js"
ROUTER_FILE = FRONTEND / "router.js"
HEADER = """// GENERATED from sellos/access/matrix.py by sellos/access/route_access.py. Do not edit by hand: change the
// matrix or routeGates.js and run `bench --site SITE execute sellos.access.route_access.write`. The test
// sellos/access/test_route_access.py fails when this file is stale.
"""


def route_gates() -> dict[str, list[str]]:
	"""{route name: [method, ...]} as routeGates.js lists them."""
	text = GATES_FILE.read_text()
	body = text[text.index("export const ROUTE_GATES = {") :]
	body = body[: body.index("\n};")]
	gates = {}
	for match in re.finditer(r'^\t"?([\w-]+)"?:\s*\[(.*?)\],?\s*$', body, re.M | re.S):
		gates[match.group(1)] = re.findall(r'"([\w.]+)"', match.group(2))
	return gates


def route_names() -> list[str]:
	return re.findall(r'^\t+name: "([\w-]+)",', ROUTER_FILE.read_text(), re.M)


def gated_methods() -> list[str]:
	return sorted({method for methods in route_gates().values() for method in methods})


def expected_roles() -> dict[str, list[str]]:
	"""{method: sorted roles} for every method a gate names that the matrix knows."""
	return {method: sorted(MATRIX[method]) for method in gated_methods() if method in MATRIX}


def generated_text() -> str:
	body = json.dumps(expected_roles(), indent="\t")
	return f"{HEADER}export const METHOD_ROLES = {body};\n"


def stored_roles() -> dict[str, list[str]]:
	"""What routeAccess.js holds now. Prettier may add trailing commas and wrap lines, so it is read as data."""
	text = ACCESS_FILE.read_text()
	body = text[text.index("METHOD_ROLES = ") + len("METHOD_ROLES = ") :].rstrip().rstrip(";")
	return json.loads(re.sub(r",(\s*[}\]])", r"\1", body))


def write() -> str:
	ACCESS_FILE.write_text(generated_text())
	return str(ACCESS_FILE)
