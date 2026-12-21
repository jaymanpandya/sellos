// SOS-AGENT-1: every route of the app, opened as every role. A page is either shown whole or replaced by the No access
// page. It never shows its frame (heading, buttons, filters) together with a refusal. The router derives its guard from
// the permission matrix (frontend/src/routeGates.js), so a page and its methods cannot disagree; this spec is the
// browser check that they do not. A route with a parameter is not opened here (it has no record to open): it has the
// same gate as its list page, which sellos/access/test_route_access.py checks.
context("SOS-AGENT-1: every route as every role", () => {
	const ROLES = [
		"platform_admin",
		"company_admin",
		"sales_manager",
		"agent",
		"channel_partner",
		"client",
	];
	const REFUSAL = /You do not have access to this\.|do not have permission|not permitted/i;

	// A user holding a role that has no page of its own gets the home page, so start from there.
	const routes = () =>
		cy.readFile("frontend/src/router.js").then((text) => {
			const found = [...text.matchAll(/path: "(\/[^":]*)",\s*name: "([\w-]+)"/g)].map(
				(m) => ({
					path: m[1],
					name: m[2],
				}),
			);
			expect(found.length, "routes read from router.js").to.be.greaterThan(40);
			return found.filter((r) => !["no-access", "not-found", "gallery"].includes(r.name));
		});

	ROLES.forEach((role) => {
		it(`${role}: no page shows its frame together with a refusal`, () => {
			let inflight = 0;
			cy.intercept("**/api/method/**", (req) => {
				inflight += 1;
				req.on("after:response", () => {
					inflight -= 1;
				});
				req.on("response", () => {});
			});
			cy.signInFresh(role);
			cy.visit("/sellos");
			cy.get("h1", { timeout: 20000 }).should("exist");
			routes().then((list) => {
				list.forEach(({ path, name }) => {
					cy.window({ log: false }).then((win) => win.__sellosRouter.push(path));
					cy.get("h1", { timeout: 20000 }).should("exist");
					// Let the page ask for its data and be answered: two frames, then no request in flight.
					cy.window({ log: false }).then(
						(win) =>
							new Cypress.Promise((resolve) =>
								win.requestAnimationFrame(() =>
									win.requestAnimationFrame(resolve),
								),
							),
					);
					cy.wrap(null, { log: false, timeout: 20000 }).should(() => {
						expect(inflight, `requests in flight on ${name}`).to.eq(0);
					});
					cy.location("pathname", { log: false }).then((here) => {
						if (here.endsWith("/no-access")) {
							// Refused whole: the No access page and nothing of the page behind it.
							cy.getByTestId("no-access").should("be.visible");
						} else {
							cy.getByTestId("no-access-message", { log: false }).should(
								"not.exist",
							);
							cy.get("main, body", { log: false })
								.first()
								.invoke("text")
								.should("not.match", REFUSAL);
						}
					});
				});
			});
		});
	});
});
