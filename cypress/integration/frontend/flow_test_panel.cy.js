// SOS-WA-6: the flow test panel in the browser. A Company Admin builds a two step flow, saves it as a Draft and
// types as the customer in the panel: the bot's question, the answer saved, the highlighted step and the records
// that would be made. Nothing is sent and nothing calls Meta or a model. A Sales Manager can open it, an Agent cannot.
const FLOW_API = "sellos.whatsapp.flows.api";

context("SOS-WA-6: flow test panel", () => {
	it("a Company Admin types a message in the panel and sees the reply and the highlighted step", () => {
		cy.signInFresh("company_admin");
		cy.intercept("**/api/method/sellos.whatsapp.flows.api.save_flow_draft*").as("saveDraft");
		cy.intercept("**/api/method/sellos.whatsapp.flows.api.run_flow_test*").as("runTest");
		cy.visit("/sellos/crm/flows");
		cy.getByTestId("flow-new").click();
		cy.getByTestId("flow-name").type(`Panel flow ${Date.now()}`);
		cy.getByTestId("flow-create").click();
		cy.getByTestId("flow-test-none").should("be.visible");

		cy.getByTestId("flow-field-keywords").filter("textarea").type("hello panel");
		cy.getByTestId("flow-palette-ask").click();
		cy.getByTestId("flow-field-key").type("area");
		cy.getByTestId("flow-field-question").filter("textarea").type("Which area?");
		cy.getByTestId("flow-palette-end").click();
		cy.get('[data-step-id="trigger"]').click({ force: true });
		cy.getByTestId("flow-out-trigger-next").click({ force: true });
		cy.getByTestId("flow-in-ask_1").click({ force: true });
		cy.get('[data-step-id="ask_1"]').first().click({ force: true });
		cy.getByTestId("flow-exit-next").click();
		cy.contains('[role="option"]', "End (end_1)").click();
		cy.getByTestId("flow-save").click();
		cy.wait("@saveDraft").its("response.statusCode").should("eq", 200);

		// Start: the bot asks its question and the Ask step is lit on the canvas.
		cy.getByTestId("flow-test-version").should("contain", "version 1");
		cy.getByTestId("flow-test-start").click();
		cy.wait("@runTest").its("response.statusCode").should("eq", 200);
		cy.getByTestId("flow-test-entry-bot").should("contain", "Which area?");
		cy.get('[data-step-id="ask_1"][data-test-state="current"]').should("exist");
		cy.getByTestId("flow-test-state").should("contain", "Waiting for a reply");

		// Type as the customer: the answer is saved and the End step is lit.
		cy.getByTestId("flow-test-input").type("Powai");
		cy.getByTestId("flow-test-send").click();
		cy.wait("@runTest");
		cy.getByTestId("flow-test-entry-customer").should("contain", "Powai");
		cy.getByTestId("flow-test-answer").should("contain", "area: Powai");
		cy.get('[data-step-id="end_1"][data-test-state="current"]').should("exist");
		cy.get('[data-step-id="ask_1"][data-test-state="visited"]').should("exist");
		cy.getByTestId("flow-test-state").should("contain", "Completed");

		// A STOP in a new test shows the suppression, and writes nothing.
		cy.getByTestId("flow-test-reset").click();
		cy.getByTestId("flow-test-start").click();
		cy.wait("@runTest");
		cy.getByTestId("flow-test-stop").click();
		cy.wait("@runTest");
		cy.getByTestId("flow-test-record")
			.filter('[data-kind="Suppression"]')
			.should("contain", "unprompted");
		cy.getByTestId("flow-test-record").filter('[data-kind="Task"]').should("exist");
		cy.getByTestId("flow-test-entry-bot").last().should("contain", "stopped our messages");
		cy.getByTestId("flow-test-state").should("contain", "Cancelled");

		// The panel runs are kept in the run log as Test runs, apart from real conversations.
		cy.apiAs(`${FLOW_API}.list_flow_runs`, { test: 1 }).then((response) => {
			expect(response.body.message.length).to.be.greaterThan(0);
			response.body.message.forEach((run) => expect(run.is_test).to.eq(1));
		});
	});

	it("a Sales Manager opens the panel and runs a flow", () => {
		cy.bench("sellos.tests.ui_fixtures.ensure_builder_flow").then(
			({ flow_name: flowName }) => {
				cy.signInFresh("sales_manager");
				cy.visit("/sellos/crm/flows");
				cy.contains('[data-testid="sellos-flow-row"]', flowName).click();
			}
		);
		cy.getByTestId("flow-test").should("be.visible");
		cy.getByTestId("flow-test-start").click();
		cy.getByTestId("flow-test-transcript").should("be.visible");
		cy.getByTestId("flow-test-state").should("contain", "Completed");
	});

	it("an Agent cannot run the panel's method", () => {
		cy.signInFresh("agent");
		cy.apiAs(`${FLOW_API}.run_flow_test`).its("status").should("eq", 403);
		cy.apiAs(`${FLOW_API}.flow_test_options`).its("status").should("eq", 403);
	});
});
