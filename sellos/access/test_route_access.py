"""SOS-AGENT-1: the web app's page guard is derived from the permission matrix, so a page and its methods
cannot disagree. Every route has a gate entry, every gate names a method the matrix knows, and the generated
`routeAccess.js` says what the matrix says now. The browser half (every route opened as every role, no page
frame with a refusal) is `cypress/integration/security/no_access_pages.cy.js`."""

import re

from frappe.tests import UnitTestCase

from sellos.access import route_access
from sellos.access.matrix import MATRIX
from sellos.access.roles import AGENT, CHANNEL_PARTNER, CLIENT, COMPANY_ADMIN, PLATFORM_ADMIN, SALES_MANAGER

# The areas each persona opens (frontend/src/personas.js). Read from the file so this test cannot drift from it.
PERSONAS_FILE = route_access.FRONTEND / "personas.js"


def persona_areas() -> dict[str, set[str]]:
	text = PERSONAS_FILE.read_text()
	found = {}
	for match in re.finditer(r'role: "([^"]+)",\s*areas: \[([^\]]*)\]', text):
		found[match.group(1)] = set(re.findall(r'"(\w+)"', match.group(2)))
	return found


def route_areas() -> dict[str, str]:
	text = route_access.ROUTER_FILE.read_text()
	return {
		m.group(1): m.group(2)
		for m in re.finditer(r'name: "([\w-]+)",\s*component: \w+,\s*meta: \{[^}]*?area: "(\w+)"', text, re.S)
	}


class TestRouteAccess(UnitTestCase):
	def test_every_route_has_a_gate_entry_and_no_gate_is_stale(self):
		names, gates = set(route_access.route_names()), set(route_access.route_gates())
		self.assertEqual(names - gates, set(), "a route with no entry in routeGates.js")
		self.assertEqual(gates - names, set(), "an entry in routeGates.js for a route that is gone")

	def test_every_gated_method_is_in_the_matrix(self):
		unknown = [m for m in route_access.gated_methods() if m not in MATRIX]
		self.assertEqual(unknown, [], "a gate names a method the matrix does not list")

	def test_the_generated_file_says_what_the_matrix_says(self):
		self.assertEqual(
			route_access.stored_roles(),
			route_access.expected_roles(),
			"routeAccess.js is stale: run bench --site SITE execute sellos.access.route_access.write",
		)

	def test_the_roles_a_page_admits_by_area_and_its_method_refuses(self):
		"""The cause of the walkthrough bug: an Agent had the crm area, so Deals opened, and deal_overview refused
		them. A route a role can reach (by area) and whose gate refuses that role is allowed only because the router
		now sends that role to No access; this lists those pairs so a reviewer sees each one on purpose."""
		areas, route_area, gates = persona_areas(), route_areas(), route_access.route_gates()
		refused = {}
		for name, area in route_area.items():
			for role, role_areas in areas.items():
				if area in role_areas and any(role not in MATRIX[m] for m in gates[name]):
					refused.setdefault(name, set()).add(role)
		# Deals and Commission are the walkthrough's pages: the Agent and the Sales Manager reach them by area only.
		self.assertEqual(refused["deals"], {AGENT, SALES_MANAGER})
		self.assertEqual(refused["commission"], {AGENT, SALES_MANAGER})
		for name in ("leads", "call-queue", "site-visits", "reports", "inventory"):
			self.assertNotIn(AGENT, refused.get(name, set()), name)
		for role in (PLATFORM_ADMIN, CLIENT, CHANNEL_PARTNER):
			self.assertNotIn(role, refused.get("reports", set()))
		for name, roles in refused.items():
			self.assertNotIn(COMPANY_ADMIN, roles, f"the Company Admin is refused {name}")
