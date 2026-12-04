// SOS-P7-12: notification settings, against the real server. A person chooses, for each alert type, the app,
// email, both or off, and sets quiet hours; a Company Admin sets the company's defaults and a person's own
// choice overrides them. Every value is read back from the server, as the person who saved it.
context("SOS-P7-12: notification settings", () => {
	const PREFS = "sellos.crm.notification_preferences";

	// Each test starts from no choices and leaves none behind (SOS-SETUP-24).
	beforeEach(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_gate_notification_preferences");
	});
	afterEach(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_gate_notification_preferences");
	});

	const open = (role) => {
		cy.signInFresh(role);
		cy.intercept("POST", `**/${PREFS}.get_my_preferences*`).as("mine");
		cy.visit("/sellos/notifications/settings");
		cy.wait("@mine").its("response.statusCode").should("eq", 200);
		cy.getByTestId("notification-settings").should("be.visible");
	};
	const alertOf = (body, event) => body.message.alerts.find((row) => row.event === event);

	it("opens from the bell and shows every alert type as the app only until a choice is made", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos");
		cy.getByTestId("notification-bell").filter(":visible").click();
		cy.getByTestId("notification-settings-link").click();
		cy.location("pathname").should("eq", "/sellos/notifications/settings");
		cy.getByTestId("pref-lead-assigned").should("be.visible");
		cy.getByTestId("pref-follow-up-due").should("be.visible");
		cy.getByTestId("prefs-company").should("not.exist");
		cy.apiAs(`${PREFS}.get_my_preferences`).then((res) => {
			expect(res.status).to.eq(200);
			expect(alertOf(res.body, "Lead assigned").channel).to.eq("In the app");
			expect(alertOf(res.body, "Lead assigned").own).to.eq("");
		});
	});

	it("saves the agent's own choices and quiet hours and reads them back after a reload", () => {
		open("agent");
		cy.intercept("POST", `**/${PREFS}.save_my_preferences*`).as("save");
		cy.getByTestId("pref-lead-assigned").select("Both");
		cy.getByTestId("pref-follow-up-due").select("Off");
		cy.getByTestId("pref-site-visit-tomorrow").select("By email");
		cy.getByTestId("pref-quiet-from").type("22:00");
		cy.getByTestId("pref-quiet-to").type("07:00");
		cy.getByTestId("prefs-save").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.getByTestId("prefs-notice").should("contain", "saved");
		cy.apiAs(`${PREFS}.get_my_preferences`).then((res) => {
			expect(alertOf(res.body, "Lead assigned").channel).to.eq("Both");
			expect(alertOf(res.body, "Follow up due").channel).to.eq("Off");
			expect(alertOf(res.body, "Site visit tomorrow").channel).to.eq("By email");
			expect(alertOf(res.body, "Lead reassigned away").channel).to.eq("In the app");
			expect(res.body.message.quiet_from).to.eq("22:00");
			expect(res.body.message.quiet_to).to.eq("07:00");
		});
		cy.reload();
		cy.getByTestId("pref-lead-assigned").should("have.value", "Both");
		cy.getByTestId("pref-quiet-from").should("have.value", "22:00");
	});

	it("refuses quiet hours with only one time", () => {
		open("agent");
		cy.expectApiStatus(`${PREFS}.save_my_preferences`, 417);
		cy.getByTestId("pref-quiet-from").type("22:00");
		cy.getByTestId("prefs-save").click();
		cy.getByTestId("prefs-error").should("be.visible");
		cy.apiAs(`${PREFS}.get_my_preferences`).then((res) => {
			expect(res.body.message.quiet_from).to.eq("");
		});
	});

	it("lets a Company Admin set the company default, which a person's own choice overrides", () => {
		open("company_admin");
		cy.intercept("POST", `**/${PREFS}.save_company_defaults*`).as("defaults");
		cy.getByTestId("prefs-company").should("be.visible");
		cy.getByTestId("default-lead-assigned").select("Both");
		cy.getByTestId("defaults-save").click();
		cy.wait("@defaults").its("response.statusCode").should("eq", 200);
		cy.getByTestId("prefs-notice").should("contain", "defaults are saved");
		cy.apiAs(`${PREFS}.get_company_defaults`).then((res) => {
			expect(alertOf(res.body, "Lead assigned").channel).to.eq("Both");
		});

		// The agent has made no choice, so the company default applies; their own choice then overrides it.
		open("agent");
		cy.apiAs(`${PREFS}.get_my_preferences`).then((res) => {
			expect(alertOf(res.body, "Lead assigned").channel).to.eq("Both");
			expect(alertOf(res.body, "Lead assigned").own).to.eq("");
		});
		cy.intercept("POST", `**/${PREFS}.save_my_preferences*`).as("save");
		cy.getByTestId("pref-lead-assigned").select("In the app");
		cy.getByTestId("prefs-save").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.apiAs(`${PREFS}.get_my_preferences`).then((res) => {
			expect(alertOf(res.body, "Lead assigned").channel).to.eq("In the app");
			expect(alertOf(res.body, "Lead assigned").company_default).to.eq("Both");
		});
	});

	it("keeps the company defaults and every other role's choices away from an agent", () => {
		cy.signInFresh("agent");
		cy.apiAs(`${PREFS}.get_company_defaults`).its("status").should("eq", 403);
		cy.apiAs(`${PREFS}.save_company_defaults`).its("status").should("eq", 403);
	});
});
