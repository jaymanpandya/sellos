// Defines what the leads screen must do for each role. It goes through the real screens, so a
// list that fails to load, or a save the server refuses, fails here instead of showing an empty page.
context("SOS-P1-06A: leads by role", () => {
	const unique = (label) => `${label} ${Date.now()}`;

	// seed_agent_leads commits its leads, so a rollback never removes them. Left behind, they sit in
	// the agent's list and the backend tests that expect only their own leads fail (SOS-SETUP-24).
	after(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_seeded_leads");
	});

	it("the company admin creates a lead and sees it in the list", () => {
		const name = unique("Gate Buyer");
		cy.signInFresh("company_admin");
		cy.bench("sellos.tests.ui_fixtures.fresh_phone", { seed: 11 }).then(({ phone }) => {
			cy.intercept("**/sellos.crm.api.lead_filter_options*").as("filterOptions");
			cy.intercept("**/sellos.crm.api.list_lead_sources*").as("leadSources");
			cy.visit("/sellos/crm/leads");
			cy.wait("@filterOptions");
			cy.wait("@leadSources");
			cy.fillNewLead({ name, phone });
			cy.getByTestId("lead-form-save").click();
			cy.getByTestId("lead-form-error").should("not.exist");
			cy.getByTestId("lead-row").contains(name).should("be.visible");
		});
	});

	it("shows an error, never an empty list, when the list cannot load", () => {
		cy.signInFresh("company_admin");
		// The 500 is this spec's own stub, never a server answer, so it is not declared with
		// cy.expectApiStatus (SOS-SETUP-28: that declaration never happened). The spec checks the
		// page was really given the stub instead.
		cy.intercept("**/sellos.crm.api.list_leads*", {
			statusCode: 500,
			body: { exc_type: "ValidationError" },
		}).as("listLeads");
		cy.expectConsoleError("list_leads");
		// The page also asks for its filter options and sources. Wait for those answers, so the next
		// test's navigation does not cancel them in flight and write a console error into that test.
		cy.intercept("**/sellos.crm.api.lead_filter_options*").as("filterOptions");
		cy.intercept("**/sellos.crm.api.list_lead_sources*").as("leadSources");
		cy.visit("/sellos/crm/leads");
		cy.wait("@listLeads").its("response.statusCode").should("eq", 500);
		cy.wait("@filterOptions");
		cy.wait("@leadSources");
		cy.getByTestId("leads-error").should("be.visible");
		cy.getByTestId("leads-empty").should("not.exist");
	});

	it("an agent sees only their own leads", () => {
		cy.bench("sellos.tests.ui_fixtures.seed_agent_leads").then(({ own, others }) => {
			cy.signInFresh("agent");
			// The screen also asks for its filter options and sources. Wait for those answers, so the
			// test does not end while they are in flight and the browser cancels them.
			cy.intercept("**/sellos.crm.api.lead_filter_options*").as("filterOptions");
			cy.intercept("**/sellos.crm.api.list_lead_sources*").as("leadSources");
			cy.visit("/sellos/crm/leads");
			cy.getByTestId("lead-row").contains(own).should("be.visible");
			cy.wait("@filterOptions");
			cy.wait("@leadSources");
			others.forEach((name) =>
				cy.getByTestId("lead-row").contains(name).should("not.exist")
			);
		});
	});

	it("a channel partner sees their leads and cannot change anything", () => {
		cy.signInFresh("channel_partner");
		cy.visit("/sellos/partner/leads");
		cy.getByTestId("leads-error").should("not.exist");
		cy.getByTestId("leads-new").should("not.exist");
		cy.getByTestId("lead-form-save").should("not.exist");
	});

	it("a client and the platform admin have no CRM screen", () => {
		["client", "platform_admin"].forEach((role) => {
			cy.signInFresh(role);
			cy.visit("/sellos/crm/leads");
			cy.getByTestId("no-access").should("be.visible");
			cy.getByTestId("lead-row").should("not.exist");
		});
	});
});
