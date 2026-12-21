// SOS-INT-3: the Send test email button on the Email card shows the real result. With a capture host (.invalid, test sites
// only) the login is not made and nothing is delivered, so the sent case is answered without a mail server; a card saved
// with no password reports the plain reason and sends nothing.
context("SOS-INT-3: Send test email", () => {
	const reset = () => cy.bench("sellos.tests.ui_fixtures.reset_integrations");
	before(reset);
	after(reset);

	beforeEach(() => {
		cy.signInFresh("company_admin");
		cy.intercept("POST", "**/sellos.config.integrations.list_integrations*").as("load");
		cy.intercept("POST", "**/sellos.config.integrations.save_integration*").as("save");
		cy.intercept("POST", "**/sellos.config.integrations.send_test_email*").as("sendTest");
		cy.visit("/sellos/company/integrations");
		cy.wait("@load");
	});

	it("reports the test email as sent", () => {
		cy.getByTestId("integration-email-host").clear().type("mail.test.invalid");
		cy.getByTestId("integration-email-port").clear().type("587");
		cy.getByTestId("integration-email-user").clear().type("mailer@example.com");
		cy.getByTestId("integration-email-password").type("smtp-spec-password-4242");
		cy.getByTestId("integration-email-from_address").clear().type("hello@example.com");
		cy.getByTestId("integration-email-send-test").click();
		cy.wait("@sendTest").its("response.statusCode").should("eq", 200);
		cy.get("@sendTest")
			.its("response.body")
			.then((body) =>
				expect(JSON.stringify(body)).to.not.contain("smtp-spec-password-4242"),
			);
		cy.getByTestId("integration-email-notice").should("contain", "A test email was sent to");
		cy.getByTestId("integration-email-error").should("not.exist");
	});

	it("shows the plain reason when the account has no password", () => {
		reset();
		cy.reload();
		cy.wait("@load");
		cy.getByTestId("integration-email-host").clear().type("mail.test.invalid");
		cy.getByTestId("integration-email-port").clear().type("587");
		cy.getByTestId("integration-email-user").clear().type("mailer@example.com");
		cy.getByTestId("integration-email-from_address").clear().type("hello@example.com");
		cy.getByTestId("integration-email-send-test").click();
		cy.wait("@sendTest");
		cy.getByTestId("integration-email-error").should("contain", "password");
		cy.getByTestId("integration-email-notice").should("not.contain", "test email was sent");
	});
});
