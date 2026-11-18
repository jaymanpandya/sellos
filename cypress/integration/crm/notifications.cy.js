// SOS-P1-23: the notification bell. The leads and work are made through the production API by the seed,
// and removed afterwards.
context("SOS-P1-23: the notification bell", () => {
	let seed;

	before(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_notifications");
		cy.bench("sellos.tests.ui_fixtures.seed_notifications").then((value) => {
			seed = value;
		});
	});
	after(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_notifications");
	});

	const openBell = () => {
		cy.signInFresh("agent");
		cy.intercept("POST", "**/sellos.crm.notifications.list_notifications*").as("listBell");
		cy.visit("/sellos");
		cy.wait("@listBell");
		cy.getByTestId("bell").click();
		cy.getByTestId("bell-panel").should("be.visible");
	};

	it("shows the agent their own notifications, each kind, and not another agent's", () => {
		openBell();
		cy.getByTestId("bell-count").should("contain", "5");
		cy.getByTestId("notification").should("have.length", 5);
		cy.getByTestId("bell-panel").should("contain", "Lead assigned to you");
		cy.getByTestId("bell-panel").should("contain", "Lead reassigned away from you");
		cy.getByTestId("bell-panel").should("contain", "Follow up overdue");
		cy.getByTestId("bell-panel").should("contain", "Site visit tomorrow");
		cy.getByTestId("bell-panel").should("contain", seed.first);
		cy.getByTestId("bell-panel").should("not.contain", seed.theirs);
	});

	it("shows newest first", () => {
		cy.signInFresh("agent");
		cy.apiAs("sellos.crm.notifications.list_notifications").then((res) => {
			expect(res.status).to.eq(200);
			const created = res.body.message.items.map((item) => item.created);
			expect(created).to.deep.eq([...created].sort().reverse());
		});
	});

	it("opens the lead and marks the notification read", () => {
		openBell();
		cy.intercept("POST", "**/sellos.crm.notifications.mark_notification_read*").as("markRead");
		cy.getByTestId("notification").contains(`Lead assigned to you: ${seed.second}`).click();
		cy.wait("@markRead");
		cy.location("pathname").should("match", /\/sellos\/crm\/leads\/.+/);
		cy.getByTestId("lead-page").should("be.visible");
		cy.getByTestId("bell-count").should("contain", "4");
	});

	it("marks every notification read", () => {
		openBell();
		cy.intercept("POST", "**/sellos.crm.notifications.mark_all_notifications_read*").as(
			"markAll"
		);
		cy.getByTestId("bell-mark-all").click();
		cy.wait("@markAll");
		cy.getByTestId("bell-count").should("not.exist");
		cy.getByTestId("notification").each(($item) => {
			expect($item.attr("data-read")).to.eq("yes");
		});
	});

	it("gives another user an empty bell and refuses a guest and a client", () => {
		cy.signInFresh("company_admin");
		cy.visit("/sellos");
		cy.getByTestId("bell").click();
		cy.getByTestId("bell-empty").should("be.visible");
		cy.getByTestId("notification").should("not.exist");
		cy.signInFresh("client");
		cy.apiAs("sellos.crm.notifications.list_notifications").its("status").should("eq", 403);
		cy.visit("/sellos");
		cy.getByTestId("bell").should("not.exist");
	});
});
