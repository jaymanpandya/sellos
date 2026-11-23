// SOS-P3-04: the Platform Admin edits a building of the market master in the web app, against the real
// server. ui_fixtures.seed_market_master loads the sample corridor file through the production loader.
// The spec checks what the screen shows against what the server holds, and that no company role gets in.
context("SOS-P3-04: the building and micro market master", () => {
	let seed;

	before(() => {
		cy.bench("sellos.tests.ui_fixtures.seed_market_master").then((made) => {
			seed = made;
		});
	});
	after(() => {
		cy.visit("/sellos");
		cy.bench("sellos.tests.ui_fixtures.remove_market_master");
	});

	const open = () => {
		cy.signInFresh("platform_admin");
		cy.intercept("POST", "**/sellos.intel.master_api.list_buildings*").as("buildings");
		cy.visit("/sellos/control/market-master");
		cy.wait("@buildings");
		cy.getByTestId("master-page").should("be.visible");
	};
	const row = (name) =>
		cy.get(`[data-testid="sellos-master-building-row"]`).filter(`:contains("${name}")`);

	it("lists the micro markets of the corridor and their buildings with CTS and RERA numbers", () => {
		open();
		cy.getByTestId("master-market-row").should("have.length.at.least", seed.markets);
		cy.getByTestId("master-market-row")
			.filter('[data-market="Sample Bandra"]')
			.should("contain", "Boundary set")
			.and("contain", "2 buildings");
		row("Sample Sea View Apartments")
			.should("contain", "C.T.S. 101/A")
			.and("contain", "P51800000001");
		row("Sample Garden Court")
			.should("contain", "CTS not known")
			.and("contain", "RERA not known");
	});

	it("edits a building: the new CTS and RERA numbers show and the server holds them", () => {
		open();
		cy.intercept("POST", "**/sellos.intel.master_api.save_building*").as("save");
		row("Sample Garden Court").find('[data-testid="sellos-master-building-edit"]').click();
		cy.getByTestId("master-building-form-name").should("have.value", "Sample Garden Court");
		cy.getByTestId("master-building-form-cts").type("C.T.S. 77/B");
		cy.getByTestId("master-building-form-rera").type("p51800000077");
		cy.getByTestId("master-building-save").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.getByTestId("master-building-saved").should("contain", "Sample Garden Court is saved.");
		row("Sample Garden Court").should("contain", "C.T.S. 77/B").and("contain", "P51800000077");
		cy.apiAs("sellos.intel.master_api.list_buildings", { search: "P51800000077" })
			.its("body.message.rows")
			.should("have.length", 1)
			.its("0.cts_number")
			.should("eq", "C.T.S. 77/B");
	});

	it("refuses a RERA number that is not one, and keeps the old number", () => {
		open();
		cy.intercept("POST", "**/sellos.intel.master_api.save_building*").as("save");
		cy.expectApiStatus("sellos.intel.master_api.save_building", 417);
		row("Sample Hill Residency").find('[data-testid="sellos-master-building-edit"]').click();
		cy.getByTestId("master-building-form-rera").clear().type("12345");
		cy.getByTestId("master-building-save").click();
		cy.wait("@save");
		cy.getByTestId("master-building-error").should("contain", "RERA number");
		cy.apiAs("sellos.intel.master_api.list_buildings", { search: "Sample Hill Residency" })
			.its("body.message.rows.0.rera_number")
			.should("eq", "P51800000002");
	});

	it("filters the buildings by micro market", () => {
		open();
		cy.getByTestId("master-filter-market").select("Sample Khar");
		cy.getByTestId("master-filter-market").closest("form").find("button[type=submit]").click();
		cy.getByTestId("master-building-row").should("have.length", 1);
		row("Sample Linking Heights").should("be.visible");
	});

	it("is not open to a company role", () => {
		["company_admin", "agent"].forEach((role) => {
			cy.signInFresh(role);
			cy.visit("/sellos/control/market-master");
			cy.getByTestId("no-access").should("be.visible");
			cy.getByTestId("master-page").should("not.exist");
		});
	});
});
