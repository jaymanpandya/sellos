// SOS-WA-7: build, publish, roll back and read the run log of a flow in the browser. A Company Admin draws a
// welcome that asks one question and ends, publishes it after the confirmation shows the check, tries the flow in
// the test panel and reads what it did in the run log. A broken draft cannot be published, a roll back makes a new
// live version, the kill switch shows who changed it, and a Sales Manager sees the versions but cannot publish.
// The server is real; nothing calls Meta or a model.
const FLOW_API = "sellos.whatsapp.flows.api";

context("SOS-WA-7: versions, publish and the run log", () => {
	it("a Company Admin builds a simple flow, publishes it, tests it and reads the run log", () => {
		const name = `Publish flow ${Date.now()}`;
		cy.signInFresh("company_admin");
		cy.intercept("**/api/method/sellos.whatsapp.flows.api.save_flow_draft*").as("saveDraft");
		cy.intercept("**/api/method/sellos.whatsapp.flows.api.publish_flow*").as("publish");
		cy.intercept("**/api/method/sellos.whatsapp.flows.api.run_flow_test*").as("runTest");
		cy.visit("/sellos/crm/flows");
		cy.getByTestId("flow-new").click();
		cy.getByTestId("flow-name").type(name);
		cy.getByTestId("flow-create").click();

		// A welcome message, one question and an end.
		cy.getByTestId("flow-field-keywords").filter("textarea").type("welcome spec");
		cy.getByTestId("flow-palette-send_message").click();
		cy.getByTestId("flow-field-text").filter("textarea").type("Welcome to our office.");
		cy.getByTestId("flow-palette-ask").click();
		cy.getByTestId("flow-field-key").type("area");
		cy.getByTestId("flow-field-question").filter("textarea").type("Which area?");
		cy.getByTestId("flow-field-save_to").select("Lead: Notes");
		cy.getByTestId("flow-palette-end").click();
		cy.get('[data-step-id="trigger"]').click({ force: true });
		cy.getByTestId("flow-out-trigger-next").click({ force: true });
		cy.getByTestId("flow-in-send_message_1").click({ force: true });
		cy.get('[data-step-id="send_message_1"]').first().click({ force: true });
		cy.getByTestId("flow-exit-next").click();
		cy.contains('[role="option"]', "Ask a question (ask_1)").click();
		cy.get('[data-step-id="ask_1"]').first().click({ force: true });
		cy.getByTestId("flow-exit-next").click();
		cy.contains('[role="option"]', "End (end_1)").click();
		cy.getByTestId("flow-save").click();
		cy.wait("@saveDraft").its("response.statusCode").should("eq", 200);

		// Publish asks first and shows the check.
		cy.getByTestId("flow-version-row").should("have.length", 1);
		cy.getByTestId("flow-publish-1").click();
		cy.getByTestId("flow-publish-verdict").should("contain", "Checked: no problems");
		cy.getByTestId("flow-publish-confirm-go").click();
		cy.wait("@publish").its("response.statusCode").should("eq", 200);
		cy.getByTestId("flow-versions-note").should("contain", "version 1 is live");
		cy.getByTestId("flow-version-row")
			.filter('[data-version="1"]')
			.should("have.attr", "data-status", "Published");

		// The kill switch shows its state and who changed it.
		cy.getByTestId("flow-killswitch").should("have.attr", "data-state", "off");
		cy.getByTestId("flow-killswitch-toggle").check({ force: true });
		cy.getByTestId("flow-killswitch").should("have.attr", "data-state", "on");
		cy.getByTestId("flow-killswitch-who").should("contain", "Last changed by");
		cy.getByTestId("flow-killswitch-toggle").uncheck({ force: true });
		cy.getByTestId("flow-killswitch").should("have.attr", "data-state", "off");

		// Send a simulated message: the question goes out, the answer is kept.
		cy.getByTestId("flow-test-start").click();
		cy.wait("@runTest").its("response.statusCode").should("eq", 200);
		cy.getByTestId("flow-test-entry-bot").should("contain", "Which area?");
		cy.getByTestId("flow-test-input").type("Powai");
		cy.getByTestId("flow-test-send").click();
		cy.wait("@runTest");
		cy.getByTestId("flow-test-state").should("contain", "Completed");

		// The run log shows the run, step by step.
		cy.getByTestId("flow-runs-link").click();
		cy.getByTestId("flow-runs-filter-test").select("Test runs");
		cy.getByTestId("flow-runs-apply").click();
		cy.getByTestId("flow-run-row").first().should("have.attr", "data-test", "1");
		cy.getByTestId("flow-run-row").first().click();
		cy.getByTestId("flow-run-state").should("contain", "Completed");
		cy.getByTestId("flow-run-step").should("have.length.greaterThan", 3);
		cy.getByTestId("flow-run-steps")
			.should("contain", "Welcome to our office.")
			.and("contain", "Which area?")
			.and("contain", "Powai");
	});

	it("a broken draft cannot be published and a roll back makes a new live version", () => {
		cy.bench("sellos.tests.ui_fixtures.ensure_published_flow", {
			name: `Roll back flow ${Date.now()}`,
		}).then(({ flow }) => {
			cy.signInFresh("company_admin");
			cy.bench("sellos.tests.ui_fixtures.save_flow_draft_for_spec", { flow, broken: 1 });
			cy.visit(`/sellos/crm/flows/${flow}`);
			cy.getByTestId("flow-publish-2").click();
			cy.getByTestId("flow-publish-verdict").should("have.attr", "data-errors", "1");
			cy.getByTestId("flow-publish-confirm-go").should("be.disabled");
			cy.getByTestId("flow-publish-cancel").click();
			cy.apiAs(`${FLOW_API}.get_flow`, { flow }).then((read) => {
				expect(
					read.body.message.versions.filter((v) => v.status === "Published")
				).to.have.length(1);
				expect(read.body.message.versions.find((v) => v.number === 1).status).to.eq(
					"Published"
				);
			});

			// Fix the draft, publish it, then roll back to version 1: a new live version 3.
			cy.bench("sellos.tests.ui_fixtures.save_flow_draft_for_spec", { flow, broken: 0 });
			cy.visit(`/sellos/crm/flows/${flow}`);
			cy.getByTestId("flow-publish-2").click();
			cy.getByTestId("flow-publish-verdict").should("contain", "Checked: no problems");
			cy.getByTestId("flow-publish-confirm-go").click();
			cy.getByTestId("flow-versions-note").should("contain", "version 2 is live");
			cy.getByTestId("flow-rollback-1").click();
			cy.getByTestId("flow-publish-confirm-go").should("not.be.disabled").click();
			cy.getByTestId("flow-versions-note").should("contain", "version 3 is live");
			cy.getByTestId("flow-version-row")
				.filter('[data-version="3"]')
				.should("have.attr", "data-status", "Published");
			cy.getByTestId("flow-version-row")
				.filter('[data-version="1"]')
				.should("have.attr", "data-status", "Retired");
		});
	});

	it("a Sales Manager sees the versions and cannot publish or read the run log", () => {
		cy.bench("sellos.tests.ui_fixtures.ensure_published_flow").then(
			({ flow, flow_name: flowName }) => {
				cy.signInFresh("sales_manager");
				cy.visit("/sellos/crm/flows");
				cy.contains('[data-testid="sellos-flow-row"]', flowName).click();
				cy.getByTestId("flow-version-row").should("have.length.greaterThan", 0);
				cy.get('[data-testid^="sellos-flow-publish-"]').should("not.exist");
				cy.get('[data-testid^="sellos-flow-rollback-"]').should("not.exist");
				cy.getByTestId("flow-runs-link").should("not.exist");
				cy.getByTestId("flow-killswitch-toggle").should("be.disabled");
				cy.apiAs(`${FLOW_API}.list_flow_runs`).its("status").should("eq", 403);
				cy.apiAs(`${FLOW_API}.get_flow`, { flow }).its("status").should("eq", 200);
			}
		);
	});

	it("an Agent cannot reach the versions or the run log", () => {
		cy.signInFresh("agent");
		cy.apiAs(`${FLOW_API}.list_flow_runs`).its("status").should("eq", 403);
		cy.apiAs(`${FLOW_API}.get_flow`, { flow: "none" }).its("status").should("eq", 403);
	});
});
