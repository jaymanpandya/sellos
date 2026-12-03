// SOS-WA-4: the flow builder in the browser. A Company Admin makes a flow, adds two steps to the canvas,
// connects them and saves a Draft. A Sales Manager sees the canvas read only. An Agent has no menu entry and
// the page and the method refuse. The server is real; nothing calls Meta or a model.
const FLOW_API = "sellos.whatsapp.flows.api";

context("SOS-WA-4: flow builder", () => {
	it("a Company Admin draws a flow, connects two steps and saves a Draft", () => {
		const name = `Builder flow ${Date.now()}`;
		cy.signInFresh("company_admin");
		cy.intercept("**/api/method/sellos.whatsapp.flows.api.save_flow_draft*").as("saveDraft");
		cy.visit("/sellos/crm/flows");
		cy.getByTestId("flow-new").click();
		cy.getByTestId("flow-name").type(name);
		cy.getByTestId("flow-create").click();

		// The canvas opens with the trigger, selected, and its panel.
		cy.getByTestId("flow-canvas").should("be.visible");
		cy.getByTestId("flow-node").should("have.length", 1);
		cy.getByTestId("flow-field-keywords").filter("textarea").type("hello builder");

		// Add two steps from the palette.
		cy.getByTestId("flow-palette-send_message").click();
		cy.getByTestId("flow-field-text").filter("textarea").type("Hello {{}{{}name}}");
		cy.getByTestId("flow-palette-end").click();
		cy.getByTestId("flow-node").should("have.length", 3);

		// Connect on the canvas (click the way out, then the way in), then cut it and use the panel's list.
		cy.get('[data-step-id="trigger"]').click({ force: true });
		cy.getByTestId("flow-out-trigger-next").click({ force: true });
		cy.getByTestId("flow-in-send_message_1").click({ force: true });
		cy.get(".vue-flow__edge").should("have.length", 1);

		cy.get('[data-step-id="send_message_1"]').first().click({ force: true });
		cy.getByTestId("flow-exit-next").click();
		cy.contains('[role="option"]', "End (end_1)").click();
		cy.get(".vue-flow__edge").should("have.length", 2);

		// Zoom and fit work.
		cy.getByTestId("flow-zoom-in").click();
		cy.getByTestId("flow-zoom-out").click();
		cy.getByTestId("flow-fit").click();

		cy.getByTestId("flow-save").click();
		cy.wait("@saveDraft").its("response.statusCode").should("eq", 200);
		cy.getByTestId("flow-saved").should("contain", "Draft saved as version 1");

		// The server holds a Draft with the same steps, and the flow is not published.
		cy.visit("/sellos/crm/flows");
		cy.contains('[data-testid="sellos-flow-row"]', name).should("contain", "Draft");
		cy.contains('[data-testid="sellos-flow-row"]', name)
			.invoke("attr", "data-flow-name")
			.should("eq", name);
		cy.apiAs(`${FLOW_API}.list_flows`).then((response) => {
			const flow = response.body.message.find((f) => f.flow_name === name);
			expect(flow.status).to.eq("Draft");
			expect(flow.published_version).to.eq(null);
			cy.apiAs(`${FLOW_API}.get_flow`, { flow: flow.name }).then((read) => {
				const graph = read.body.message.graph;
				expect(read.body.message.versions[0].status).to.eq("Draft");
				expect(graph.steps.map((s) => s.type)).to.deep.equal([
					"trigger",
					"send_message",
					"end",
				]);
				expect(graph.steps[0].keywords).to.deep.equal(["hello builder"]);
				expect(graph.steps[0].next).to.eq("send_message_1");
				expect(graph.steps[1].next).to.eq("end_1");
			});
		});
	});

	it("checks a field as it is typed and will not save a step with a problem", () => {
		cy.signInFresh("company_admin");
		cy.visit("/sellos/crm/flows");
		cy.getByTestId("flow-new").click();
		cy.getByTestId("flow-name").type(`Checked flow ${Date.now()}`);
		cy.getByTestId("flow-create").click();
		cy.getByTestId("flow-palette-ask").click();
		cy.getByTestId("flow-field-key").type("Budget");
		cy.getByTestId("flow-error-key").should("contain", "lower case");
		cy.getByTestId("flow-save").click();
		cy.getByTestId("flow-problems").should("be.visible");
		cy.getByTestId("flow-error").should("contain", "need fixing");
	});

	it("a Sales Manager sees the canvas read only", () => {
		cy.bench("sellos.tests.ui_fixtures.ensure_builder_flow").then(
			({ flow_name: flowName }) => {
				cy.signInFresh("sales_manager");
				cy.visit("/sellos/crm/flows");
				cy.getByTestId("flows-page").should("be.visible");
				cy.getByTestId("flow-new").should("not.exist");
				cy.contains('[data-testid="sellos-flow-row"]', flowName).click();
			}
		);
		cy.getByTestId("flow-readonly").should("be.visible");
		cy.getByTestId("flow-save").should("not.exist");
		cy.getByTestId("flow-palette-end").should("not.exist");
		cy.getByTestId("flow-delete").should("not.exist");
		cy.getByTestId("flow-node").should("have.length", 3);
		cy.getByTestId("flow-fit").should("be.visible");
	});

	it("an Agent has no menu entry, no page and no method", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos");
		cy.getByTestId("nav").should("be.visible");
		cy.getByTestId("nav").contains("WhatsApp flows").should("not.exist");
		cy.visit("/sellos/crm/flows");
		cy.getByTestId("no-access").should("exist");
		cy.apiAs(`${FLOW_API}.list_flows`).its("status").should("eq", 403);
		cy.apiAs(`${FLOW_API}.save_flow_draft`).its("status").should("be.oneOf", [403, 405]);
	});
});
