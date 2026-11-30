// SOS-P4-12: a campaign form embedded in a page submits to SellOS. The Company Admin opens the form's test page (a
// page served from an allowed domain, the address of this site) and the visitor fills the form in with UTM details in
// the address: the lead carries the campaign and the UTM details. The same form from a page that is not on the
// form's domains gets the one short refusal and no lead is made. The forms the spec makes are removed afterwards.
context("SOS-P4-12: submit an embedded campaign form into SellOS", () => {
	const ALLOWED = "Gate Campaign Embed Allowed";
	const ELSEWHERE = "Gate Campaign Embed Elsewhere";
	const host = () => new URL(Cypress.config("baseUrl")).hostname;
	const clean = () => cy.bench("sellos.tests.ui_fixtures.remove_gate_campaign_forms");
	const row = (name) =>
		cy
			.get(`[data-testid="sellos-campaign-form-row"]`)
			.contains(name)
			.parents("tr, li")
			.first();

	// Rotate the key on the screen (so the snippet holds it), then choose Open test page on the row and visit the
	// address the screen would have opened, with the UTM details added to the page address.
	const openTestPage = (name) => {
		cy.visit("/sellos/campaign-forms");
		cy.window().then((win) => cy.stub(win, "open").as("open"));
		cy.getByTestId("campaign-forms-rotate").click();
		cy.getByTestId("campaign-forms-rotate-confirm").click();
		cy.getByTestId("campaign-forms-key").should("be.visible");
		row(name).find('[data-testid="sellos-row-menu-button"]').click();
		cy.contains('[role="menuitem"]', "Open test page").click();
		cy.get("@open")
			.should("have.been.calledOnce")
			.its("firstCall.args.0")
			.then((url) => {
				expect(url).to.contain("/assets/sellos/campaign-form-test.html#");
				cy.visit(
					url.replace(
						"campaign-form-test.html#",
						"campaign-form-test.html?utm_source=google&utm_medium=cpc&utm_campaign=spring&utm_term=2%20bhk&utm_content=banner#"
					)
				);
			});
	};
	const fillAndSend = (phone) => {
		cy.get(".sellos-campaign-form .sellos-form-row-name input").type("Gate Embed Visitor");
		cy.get(".sellos-campaign-form .sellos-form-row-phone input").type(phone);
		cy.get(".sellos-campaign-form .sellos-form-consent").should("not.contain", "{company}");
		cy.get(".sellos-campaign-form .sellos-form-submit").click();
	};

	beforeEach(() => {
		cy.bench("sellos.tests.ui_fixtures.make_gate_campaign_embed_forms", { host: host() }).as(
			"made"
		);
		cy.signInFresh("company_admin");
	});
	after(clean);

	it("thanks the visitor with a reference and tags the lead with the campaign and UTM details", () => {
		openTestPage(ALLOWED);
		cy.get("@made").then((made) => {
			fillAndSend(made.phone);
			cy.get(".sellos-campaign-form .sellos-form-thanks").should("contain", "Reference:");
			cy.bench("sellos.tests.ui_fixtures.gate_campaign_lead", { phone: made.phone }).then(
				({ lead }) => {
					expect(lead.campaign).to.eq("gate-embed-allowed");
					expect(lead.utm_source).to.eq("google");
					expect(lead.utm_medium).to.eq("cpc");
					expect(lead.utm_campaign).to.eq("spring");
					cy.visit(`/sellos/crm/leads/${lead.name}`);
					cy.getByTestId("lead-campaign").should("contain", "gate-embed-allowed");
					cy.getByTestId("lead-utm-source").should("contain", "google");
					cy.getByTestId("lead-utm-campaign").should("contain", "spring");
					cy.getByTestId("lead-consent").should("be.visible");
				}
			);
		});
	});

	it("refuses the same form from a page that is not on the form's domains and makes no lead", () => {
		cy.expectApiStatus("sellos.crm.website_form.submit_website_lead", 400);
		openTestPage(ELSEWHERE);
		cy.get("@made").then((made) => {
			fillAndSend(made.phone);
			cy.get(".sellos-campaign-form .sellos-form-failed").should(
				"contain",
				"We could not take this form"
			);
			cy.get(".sellos-campaign-form .sellos-form-thanks").should("not.exist");
			cy.bench("sellos.tests.ui_fixtures.gate_campaign_lead", { phone: made.phone })
				.its("lead")
				.should("eq", null);
		});
	});
});
