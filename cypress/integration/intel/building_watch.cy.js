// SOS-P3-11: an agent watches and unwatches a building on the Buildings screen, against the real server. The
// buildings come from sellos.tests.ui_fixtures.seed_building_review and are removed afterwards, with their
// watches (SOS-SETUP-24).
context("SOS-P3-11: watching a building", () => {
	let made;

	beforeEach(() => {
		cy.bench("sellos.tests.ui_fixtures.seed_building_review").then((data) => {
			made = data;
		});
	});

	afterEach(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_gate_buildings");
	});

	const openBuilding = (name) => {
		cy.getByTestId("building-row").contains(name).click();
		cy.getByTestId("building-form").should("be.visible");
	};

	it("an agent watches a building, sees it marked and stops watching it again", () => {
		cy.signInFresh("agent");
		cy.intercept("POST", "**/api/method/sellos.intel.watch_api.watch_building*").as("watch");
		cy.intercept("POST", "**/api/method/sellos.intel.watch_api.unwatch_building*").as(
			"unwatch"
		);
		cy.visit("/sellos/inventory/buildings");
		cy.getByTestId("building-row").should("have.length.at.least", 2);
		cy.getByTestId("building-row")
			.contains(made.first)
			.closest("[data-testid=sellos-building-row]")
			.find("[data-testid=sellos-building-watching]")
			.should("not.exist");
		openBuilding(made.first);
		cy.getByTestId("building-watch").should("contain", "Watch this building").click();
		cy.wait("@watch").its("response.statusCode").should("eq", 200);
		cy.getByTestId("buildings-notice").should("contain", "You are watching the building");
		cy.getByTestId("building-form").should("be.visible");
		cy.getByTestId("building-watch").should("contain", "Stop watching");
		cy.reload();
		cy.getByTestId("building-row")
			.contains(made.first)
			.closest("[data-testid=sellos-building-row]")
			.find("[data-testid=sellos-building-watching]")
			.should("contain", "Watching");
		openBuilding(made.first);
		cy.getByTestId("building-watch").should("contain", "Stop watching").click();
		cy.wait("@unwatch").its("response.statusCode").should("eq", 200);
		cy.getByTestId("buildings-notice").should("contain", "You stopped watching");
		cy.reload();
		cy.getByTestId("building-row").should("have.length.at.least", 2);
		cy.getByTestId("building-row")
			.contains(made.first)
			.closest("[data-testid=sellos-building-row]")
			.find("[data-testid=sellos-building-watching]")
			.should("not.exist");
	});

	it("a company admin has no watch button", () => {
		cy.signInFresh("company_admin");
		cy.visit("/sellos/inventory/buildings");
		cy.getByTestId("building-row").should("have.length.at.least", 2);
		openBuilding(made.first);
		cy.getByTestId("building-watch").should("not.exist");
	});
});
