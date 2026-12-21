// SOS-INT-2: saving the Email card makes the company able to send mail. A Company Admin saves SMTP details on
// Integrations, Users no longer says the company can not send email, and Add user reports the invitation as sent.
// The host ends in .invalid, which the test site treats as a capture host: no login is made and nothing is delivered.
context("SOS-INT-2: the Email card sends mail", () => {
	const reset = () => cy.bench("sellos.tests.ui_fixtures.reset_integrations");
	const tag = Date.now();
	const invitee = `gate_invited_${tag}@example.com`;
	before(() => {
		reset();
		cy.bench("sellos.tests.ui_fixtures.remove_gate_users");
	});
	after(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_gate_users");
		reset();
	});

	it("shows the note before email is set up, then none after the Email card is saved", () => {
		cy.signInFresh("company_admin");
		cy.intercept("POST", "**/sellos.access.users.list_users*").as("listUsers");
		cy.visit("/sellos/company/users");
		cy.wait("@listUsers");
		cy.getByTestId("users-mail-note").should("contain", "can not send email");

		cy.intercept("POST", "**/sellos.config.integrations.list_integrations*").as("load");
		cy.intercept("POST", "**/sellos.config.integrations.save_integration*").as("save");
		cy.visit("/sellos/company/integrations");
		cy.wait("@load");
		cy.getByTestId("integration-email").should("contain", "Only SMTP sends mail today");
		cy.getByTestId("integration-email-host").type("mail.test.invalid");
		cy.getByTestId("integration-email-port").type("587");
		cy.getByTestId("integration-email-user").type("mailer@example.com");
		cy.getByTestId("integration-email-password").type("smtp-spec-password-4242");
		cy.getByTestId("integration-email-from_address").type("hello@example.com");
		cy.getByTestId("integration-email-save").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.get("@save")
			.its("response.body")
			.then((body) => expect(JSON.stringify(body)).to.not.contain("smtp-spec-password-4242"));
		cy.getByTestId("integration-email-status").should("contain", "Not tested");

		cy.visit("/sellos/company/users");
		cy.wait("@listUsers");
		cy.getByTestId("users-page").should("be.visible");
		cy.getByTestId("users-mail-note").should("not.exist");
	});

	it("reports the invitation as sent", () => {
		cy.signInFresh("company_admin");
		cy.intercept("POST", "**/sellos.access.users.list_users*").as("listUsers");
		cy.intercept("POST", "**/sellos.access.users.invite_user*").as("invite");
		cy.visit("/sellos/company/users");
		cy.wait("@listUsers");
		cy.getByTestId("users-add").click();
		cy.getByTestId("users-email").type(invitee);
		cy.getByTestId("users-first-name").type("Gate Mail");
		cy.getByTestId("users-invite").click();
		cy.wait("@invite").its("response.statusCode").should("eq", 200);
		cy.getByTestId("users-notice").should("contain", "Invitation sent to").and("not.contain", "not sent");
	});
});
