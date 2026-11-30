// SOS-P4-11: a Company Admin builds a campaign form in the web app against the real server, copies its snippet and
// WordPress shortcode, adds an allowed domain, turns it Off and archives it. No other role opens the screen. The
// forms the spec makes are removed afterwards (the app never deletes one).
context("SOS-P4-11: build campaign forms and copy them onto the website", () => {
	const NAME = "Gate Campaign Baner launch";
	const TAG = "gate-baner-launch";
	const clean = () => cy.bench("sellos.tests.ui_fixtures.remove_gate_campaign_forms");
	const row = () =>
		cy
			.get(`[data-testid="sellos-campaign-form-row"]`)
			.contains(NAME)
			.parents("tr, li")
			.first();
	const menu = (label) => {
		row().find('[data-testid="sellos-row-menu-button"]').click();
		cy.contains('[role="menuitem"]', label).click();
	};
	// A textarea's test id sits on its wrapper as well, so a spec reads or types in the textarea itself.
	const area = (id) => cy.get(`textarea[data-testid="sellos-${id}"]`);
	const open = () => {
		cy.intercept("POST", "**/sellos.crm.campaign_forms.list_campaign_forms*").as("list");
		cy.visit("/sellos/campaign-forms");
		cy.wait("@list");
		cy.getByTestId("campaign-forms-page").should("be.visible");
	};

	before(clean);
	after(clean);
	beforeEach(() => {
		clean();
		cy.signInFresh("company_admin");
	});

	it("makes a form with the default wording and shows a snippet with only the Lead intake key", () => {
		open();
		cy.intercept("POST", "**/sellos.crm.campaign_forms.save_campaign_form*").as("save");
		cy.getByTestId("campaign-forms-new").click();
		cy.getByTestId("campaign-form-name").type(NAME);
		cy.getByTestId("campaign-form-tag").type(TAG);
		cy.getByTestId("campaign-form-field-email").should("not.be.checked");
		cy.getByTestId("campaign-form-field-name").should("be.checked").and("be.disabled");
		cy.getByTestId("campaign-form-field-phone").should("be.checked").and("be.disabled");
		cy.getByTestId("campaign-form-wording-preview")
			.should("not.contain", "{company}")
			.and("contain", "may contact me about my enquiry");
		cy.getByTestId("campaign-form-save").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.get("@save")
			.its("response.body.message.consent_wording_shown")
			.should("not.contain", "{company}");
		row().should("contain", TAG);

		// The key is shown once, after a warning that copied snippets must be updated.
		cy.getByTestId("campaign-forms-key-warning").should("contain", "must be updated");
		cy.intercept("POST", "**/sellos.crm.campaign_forms.rotate_campaign_key*").as("rotate");
		cy.getByTestId("campaign-forms-rotate").click();
		cy.getByTestId("campaign-forms-rotate-confirm").click();
		cy.wait("@rotate").its("response.statusCode").should("eq", 200);
		cy.getByTestId("campaign-forms-key").should("be.visible").invoke("val").as("key");

		cy.intercept("POST", "**/sellos.crm.campaign_forms.campaign_form_snippets*").as(
			"snippets"
		);
		menu("Copy snippet");
		cy.wait("@snippets").its("response.statusCode").should("eq", 200);
		cy.get("@key").then((key) => {
			area("campaign-snippet-embed").should(($box) => {
				const embed = $box.val();
				expect(embed).to.contain(key);
				expect(embed).to.contain("<div");
				expect(embed).to.contain("<script");
				expect(embed.toLowerCase()).to.not.contain("iframe");
				expect(embed.toLowerCase()).to.not.contain("style");
			});
			area("campaign-snippet-shortcode-code").should(($box) => {
				const code = $box.val();
				expect(code).to.contain("add_shortcode");
				expect(code).to.contain(key);
				expect(code.toLowerCase()).to.not.contain("iframe");
			});
		});
		cy.get('input[data-testid="sellos-campaign-snippet-shortcode"]').should(($box) =>
			expect($box.val()).to.match(/^\[sellos_form id="[a-z0-9]+"\]$/)
		);
		cy.getByTestId("campaign-snippets").should("not.contain", "PASTE_YOUR_LEAD_INTAKE_KEY");
	});

	it("adds an allowed domain, turns the form Off and archives it, and keeps it in the archive", () => {
		open();
		cy.intercept("POST", "**/sellos.crm.campaign_forms.save_campaign_form*").as("save");
		cy.getByTestId("campaign-forms-new").click();
		cy.getByTestId("campaign-form-name").type(NAME);
		cy.getByTestId("campaign-form-tag").type(TAG);
		area("campaign-form-domains-input").type("https://www.example.com/landing");
		cy.getByTestId("campaign-form-save").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		row()
			.find('[data-testid="sellos-campaign-form-domains"]')
			.should("contain", "www.example.com");
		row().find('[data-testid="sellos-campaign-form-status"]').should("contain", "Active");

		menu("Turn off");
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		row().find('[data-testid="sellos-campaign-form-status"]').should("contain", "Off");

		cy.intercept("POST", "**/sellos.crm.campaign_forms.archive_campaign_form*").as("archive");
		menu("Archive");
		cy.wait("@archive").its("response.statusCode").should("eq", 200);
		cy.contains('[data-testid="sellos-campaign-form-row"]', NAME).should("not.exist");
		cy.getByTestId("campaign-forms-archived-toggle").check();
		row().find('[data-testid="sellos-campaign-form-status"]').should("contain", "Archived");
		cy.bench("sellos.tests.ui_fixtures.remove_gate_campaign_forms")
			.its("forms")
			.should("eq", 1);
	});

	it("is closed to an agent", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos/campaign-forms");
		cy.getByTestId("campaign-forms-page").should("not.exist");
		cy.contains("No access").should("be.visible");
	});
});
