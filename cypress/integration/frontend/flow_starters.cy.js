// SOS-WA-8: the starter workflows in the browser. A Company Admin opens the gallery, sees the ten bots, copies one
// and lands on its Draft in the canvas. A Sales Manager reads the gallery but cannot copy. Nothing calls Meta.
context("SOS-WA-8: starter workflows", () => {
	// The copy a spec makes is archived, so the flow list the other specs and the walk through read stays as it was.
	before(() => cy.bench("sellos.tests.ui_fixtures.archive_copied_starters"));
	after(() => cy.bench("sellos.tests.ui_fixtures.archive_copied_starters"));

	it("a Company Admin copies a starter and sees it open in the canvas as a Draft", () => {
		cy.signInFresh("company_admin");
		cy.intercept("**/api/method/sellos.whatsapp.starters.use_starter_workflow*").as("use");
		cy.visit("/sellos/crm/flows");
		cy.getByTestId("flow-starters-open").click();
		cy.getByTestId("flow-starter").should("have.length", 10);
		cy.get('[data-starter="human-handoff"]').should("contain", "Human handoff");
		cy.getByTestId("flow-starter-use-human-handoff").click();
		cy.wait("@use").its("response.statusCode").should("eq", 200);
		cy.location("pathname").should("match", /\/sellos\/crm\/flows\/FLOW-\d+$/);
		// The canvas opens with the bot's own steps, as a Draft that is not live.
		cy.get("[data-step-id]").should("have.length.greaterThan", 2);
		cy.getByTestId("flow-save").should("be.visible");
		cy.visit("/sellos/crm/flows");
		cy.getByTestId("flow-list")
			.contains('[data-testid="sellos-flow-row"]', "Human handoff")
			.should("contain", "Draft");
	});

	it("a Sales Manager reads the gallery and has no copy button", () => {
		cy.signInFresh("sales_manager");
		cy.visit("/sellos/crm/flows/starters");
		cy.getByTestId("flow-starter").should("have.length", 10);
		cy.getByTestId("flow-starters-readonly").should("be.visible");
		cy.get('[data-testid^="sellos-flow-starter-use-"]').should("not.exist");
	});
});
