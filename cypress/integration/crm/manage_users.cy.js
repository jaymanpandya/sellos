// SOS-P1-17: a Company Admin invites an agent, sets a mobile number, and deactivates them, in the web
// app. The invited person sets a password from the invitation and signs in, then cannot after they are
// deactivated. The site has no outgoing email yet (SOS-P0-13), so the spec takes the invitation link
// from the server, which is the link the mail carries.
context("SOS-P1-17: manage users", () => {
	const email = `cy_invited_${Date.now()}@example.com`;
	const PASSWORD = "InviteSpec#Pass2026!q";

	before(() => cy.bench("sellos.tests.ui_fixtures.remove_invited_users"));
	after(() => cy.bench("sellos.tests.ui_fixtures.remove_invited_users"));

	const login = (user, pwd) =>
		cy.request({
			url: "/api/method/login",
			method: "POST",
			body: { usr: user, pwd },
			failOnStatusCode: false,
		});

	it("invites an agent, sets a number, the agent signs in, then is deactivated", () => {
		cy.signInFresh("company_admin");
		cy.visit("/sellos/company/users");
		cy.getByTestId("users-page").should("be.visible");
		cy.getByTestId("users-role").find("option").should("have.length", 2);
		cy.getByTestId("users-role")
			.should("contain.text", "Agent")
			.and("contain.text", "Company Admin");
		cy.getByTestId("users-role").should("not.contain.text", "Platform");

		cy.getByTestId("users-first-name").type("Spec Invited");
		cy.getByTestId("users-email").type(email);
		cy.getByTestId("users-role").select("Agent");
		cy.getByTestId("users-invite").click();
		cy.getByTestId("users-error").should("not.exist");
		cy.getByTestId("users-notice").should("contain.text", email);
		cy.contains('[data-testid="sellos-users-row"]', email).as("row");

		// With no number the agent is shown as unable to use click to call.
		cy.get("@row").find('[data-testid="sellos-users-no-call"]').should("be.visible");

		// A number that is not +91 and ten digits is refused, and one that is, is saved.
		cy.expectApiStatus("sellos.access.users.set_mobile", 417);
		cy.get("@row").find('[data-testid="sellos-users-edit-mobile"]').click();
		cy.get("@row").find('[data-testid="sellos-users-mobile-input"]').type("12345");
		cy.get("@row").find('[data-testid="sellos-users-mobile-save"]').click();
		cy.getByTestId("users-error").should("contain.text", "+91 and ten digits");
		cy.bench("sellos.tests.ui_fixtures.fresh_phone", { seed: Date.now() % 100000 }).then(
			({ phone }) => {
				cy.get("@row")
					.find('[data-testid="sellos-users-mobile-input"]')
					.clear()
					.type(phone);
				cy.get("@row").find('[data-testid="sellos-users-mobile-save"]').click();
				cy.get("@row")
					.find('[data-testid="sellos-users-number"]')
					.should("contain.text", phone);
			}
		);
		cy.get("@row").find('[data-testid="sellos-users-no-call"]').should("not.exist");

		// The invited person sets a password from the invitation and signs in to the web app.
		cy.bench("sellos.tests.ui_fixtures.invitation_link", { email }).then(({ link }) => {
			cy.clearAllCookies(); // the invited person has no session yet
			const key = new URL(link).searchParams.get("key");
			cy.request({
				url: "/api/method/frappe.core.doctype.user.user.update_password",
				method: "POST",
				body: { new_password: PASSWORD, key },
			})
				.its("status")
				.should("eq", 200);
		});
		cy.clearAllCookies();
		login(email, PASSWORD).its("status").should("eq", 200);
		cy.visit("/sellos");
		cy.getByTestId("home-welcome").should("be.visible");
		cy.visit("/sellos/company/users");
		cy.getByTestId("no-access").should("be.visible");
		cy.getByTestId("users-invite").should("not.exist");

		// The Company Admin deactivates them: their sign in stops and the open work is listed.
		cy.signInFresh("company_admin");
		cy.visit("/sellos/company/users");
		cy.contains('[data-testid="sellos-users-row"]', email).as("again");
		cy.get("@again").find('[data-testid="sellos-users-deactivate"]').click();
		cy.getByTestId("users-error").should("not.exist");
		cy.getByTestId("users-handover").should("contain.text", "can no longer sign in");
		cy.getByTestId("users-handover-leads").should("contain.text", "Open leads: 0");
		cy.getByTestId("users-handover-tasks").should("contain.text", "Open tasks: 0");
		cy.get("@again")
			.find('[data-testid="sellos-users-status"]')
			.should("contain.text", "Deactivated");
		cy.clearAllCookies();
		login(email, PASSWORD).its("status").should("be.greaterThan", 399);
	});

	it("no other role has the users screen, and a Company Admin cannot deactivate themselves", () => {
		["agent", "client", "channel_partner", "platform_admin"].forEach((role) => {
			cy.signInFresh(role);
			cy.visit("/sellos/company/users");
			cy.getByTestId("no-access").should("be.visible");
			cy.getByTestId("users-invite").should("not.exist");
		});
		cy.signInFresh("company_admin");
		cy.visit("/sellos/company/users");
		cy.contains('[data-testid="sellos-users-row"]', "Gate Company Admin")
			.find('[data-testid="sellos-users-deactivate"]')
			.should("not.exist");
	});
});
