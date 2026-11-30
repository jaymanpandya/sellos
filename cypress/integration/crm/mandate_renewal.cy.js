// SOS-P7-11: an Agent opens the Mandates ending list, finds the mandate that ends in 10 days with its Expiring
// badge, renews it from the row menu with a new end date and the new signed document, and sees it leave the list
// and the renewal in the mandate's history. The seller the spec makes ("Gate Seller Mandate ...") is removed after.
context("SOS-P7-11: mandate renewal from the expiring list", () => {
	const row = (title) => cy.get(`[data-testid="sellos-ending-row"][data-title="${title}"]`);
	const openEnding = () => {
		cy.intercept("POST", "**/sellos.inventory.mandates.mandates_ending*").as("ending");
		cy.visit("/sellos/crm/mandates/ending");
		cy.wait("@ending");
	};

	before(() => cy.bench("sellos.tests.ui_fixtures.remove_seeded_leads"));
	after(() => cy.bench("sellos.tests.ui_fixtures.remove_seeded_leads"));

	it("lists an expiring mandate and renews it, keeping the history", () => {
		cy.bench("sellos.tests.ui_fixtures.make_gate_expiring_mandate").then((made) => {
			cy.signInFresh("agent");
			openEnding();
			row(made.title)
				.should("have.attr", "data-expiry", "Expiring")
				.and("contain", "days left");

			// The agent filter keeps the agent's own mandate; clearing it lists them all again.
			cy.optionTexts("ending-filter-agent").then((texts) => {
				expect(texts[0]).to.eq("All agents");
				expect(texts.length).to.be.gte(2);
				cy.getByTestId("ending-filter-agent").select(texts[1]);
			});
			row(made.title).should("exist");
			cy.getByTestId("ending-filter-clear").click();

			cy.intercept("POST", "**/sellos.inventory.mandates.renew_mandate*").as("renew");
			row(made.title).find('[data-testid="sellos-row-menu-button"]').click();
			cy.contains('[role="menuitem"]', "Renew").click();

			cy.getByTestId("renew-end-date").type(made.new_end_date);
			cy.getByTestId("renew-file").selectFile({
				contents: Cypress.Buffer.from(made.pdf, "base64"),
				fileName: "renewal.pdf",
				mimeType: "application/pdf",
			});
			cy.getByTestId("renew-save").click();
			cy.wait("@renew").its("response.statusCode").should("eq", 200);
			cy.wait("@ending");
			cy.getByTestId("ending-notice").should("contain", "renewed");
			cy.get(`[data-testid="sellos-ending-row"][data-title="${made.title}"]`).should(
				"not.exist"
			);

			// The mandate keeps the renewal in its history.
			cy.visit("/sellos/crm/mandates");
			cy.get(`[data-testid="sellos-mandate-row"][data-title="${made.title}"]`).click();
			cy.getByTestId("mandate-renewal").should("have.length", 1);
		});
	});
});
