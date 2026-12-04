// SOS-FIX-LISTS: the Site visits list names the project, and the Deals Status cell shows the approval date only,
// with who approved it in the tooltip. Both run against the real server and remove what they make.
context("SOS-FIX-LISTS: small fixes to the lists", () => {
	afterEach(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_seeded_leads");
		cy.bench("sellos.tests.ui_fixtures.remove_gate_commission");
	});

	it("shows the project name on tomorrow's visits, never a project code", () => {
		cy.bench("sellos.tests.ui_fixtures.seed_board_leads").then((seed) => {
			cy.signInFresh("agent");
			cy.visit(`/sellos/crm/leads/${seed.leads.old}`);
			cy.intercept("POST", "**/api/method/sellos.crm.api.save_site_visit*").as("book");
			cy.getByTestId("tab-visits").click();
			cy.getByTestId("lead-visit-project").type("Gate Fix Heights");
			cy.bench("sellos.tests.ui_fixtures.site_date", { days: 1, at: "10:00" }).then((r) =>
				cy.getByTestId("lead-visit-when").type(r.date)
			);
			cy.getByTestId("lead-visit-save").click();
			cy.wait("@book").its("response.statusCode").should("eq", 200);
			cy.visit("/sellos/crm/visits");
			cy.getByTestId("visits-tomorrow-item")
				.contains("Gate Fix Heights")
				.should("be.visible");
			cy.getByTestId("visits-tomorrow")
				.invoke("text")
				.should("not.match", /PRJ-\d+/);
		});
	});

	it("shows the approval date only in the Deals Status cell, with who approved in the tooltip", () => {
		cy.bench("sellos.tests.ui_fixtures.make_gate_commission", { stage: "waiting" }).then(
			(made) => {
				cy.signInFresh("company_admin");
				cy.visit("/sellos/crm/deals");
				cy.get(`[data-testid="sellos-deal-row"][data-client="${made.client}"]`).as("row");
				cy.get("@row")
					.find('[data-testid="sellos-deal-approved"]')
					.invoke("text")
					.should("match", /^\s*\d{1,2} [A-Z][a-z]{2} \d{4}\s*$/);
				cy.get("@row")
					.find('[data-testid="sellos-deal-approved"]')
					.should("have.attr", "title")
					.and("match", /^Approved by \S.* on \d{1,2} [A-Z][a-z]{2} \d{4}$/);
				// A unit deal is named like a property: Flat, project, city.
				cy.get("@row").should("contain", `Flat C101, ${made.project}, Pune`);
			}
		);
	});
});
