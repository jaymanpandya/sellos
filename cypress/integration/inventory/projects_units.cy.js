// SOS-P4-01: developers, projects, units and properties. The spec makes its own records (names start
// with Gate Inventory) and removes them afterwards (SOS-SETUP-24).
context("SOS-P4-01: projects, units and properties", () => {
	const tag = Date.now();
	const developer = `Gate Inventory Builders ${tag}`;
	const projectName = `Gate Inventory Heights ${tag}`;
	const rera = `P${tag}`;
	const row = (number) => cy.contains("[data-testid=sellos-unit-row]", number);

	after(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_gate_inventory");
	});

	it("a company admin creates a project with its RERA number and adds units", () => {
		cy.signInFresh("company_admin");
		cy.intercept("POST", "**/api/method/sellos.inventory.api.save_developer").as(
			"saveDeveloper"
		);
		cy.intercept("POST", "**/api/method/sellos.inventory.api.save_project").as("saveProject");
		cy.intercept("POST", "**/api/method/sellos.inventory.api.save_unit").as("saveUnit");
		cy.intercept("POST", "**/api/method/sellos.inventory.api.get_project*").as("getProject");
		cy.visit("/sellos/inventory/projects");
		cy.getByTestId("projects-new").click();
		cy.getByTestId("project-form-name").type(projectName);
		cy.getByTestId("developer-new").type(developer);
		cy.getByTestId("developer-add-button").click();
		cy.wait("@saveDeveloper").its("response.statusCode").should("eq", 200);
		cy.getByTestId("project-form-developer")
			.find("option:selected")
			.should("have.text", developer);
		cy.getByTestId("project-form-rera").type(rera);
		cy.getByTestId("project-form-city").type("Mumbai");
		cy.getByTestId("project-form-locality").type("Andheri West");
		cy.getByTestId("project-form").submit();
		cy.wait("@saveProject").its("response.statusCode").should("eq", 200);
		cy.location("pathname").should("match", /\/sellos\/inventory\/projects\/PRJ-/);
		cy.wait("@getProject").its("response.statusCode").should("eq", 200);
		cy.getByTestId("project-rera").should("have.text", rera);

		cy.getByTestId("unit-form-number").type("1201");
		cy.getByTestId("unit-form-configuration").select("2 BHK");
		cy.getByTestId("unit-form-area").type("745.5");
		cy.getByTestId("unit-form-floor").type("12");
		cy.getByTestId("unit-form-parking").clear().type("1");
		cy.getByTestId("unit-form").submit();
		cy.wait("@saveUnit").its("response.statusCode").should("eq", 200);
		cy.wait("@getProject");
		row("1201").find("[data-testid=sellos-unit-detail]").should("contain", "2 BHK");
		row("1201").find("[data-testid=sellos-unit-detail]").should("contain", "745.5 sq ft");
		row("1201").find("[data-testid=sellos-unit-detail]").should("contain", "1 parking");
		row("1201").find("[data-testid=sellos-unit-log-line]").should("have.length", 1);

		cy.getByTestId("unit-form-number").type("1202");
		cy.getByTestId("unit-form-configuration").select("3 BHK");
		cy.getByTestId("unit-form-area").type("1010");
		cy.getByTestId("unit-form-floor").type("12");
		cy.getByTestId("unit-form").submit();
		cy.wait("@saveUnit");
		cy.wait("@getProject");
		cy.getByTestId("unit-row").should("have.length", 2);

		// A repeated unit number is refused with the reason, and nothing is added.
		cy.getByTestId("unit-form-number").type("1201");
		cy.getByTestId("unit-form-area").type("500");
		cy.getByTestId("unit-form").submit();
		cy.expectApiStatus("sellos.inventory.api.save_unit", 409);
		cy.wait("@saveUnit").its("response.statusCode").should("eq", 409);
		cy.getByTestId("unit-form-error").should("contain", "already in this project");
		cy.getByTestId("unit-row").should("have.length", 2);

		cy.visit("/sellos/inventory/projects");
		cy.getByTestId("project-row")
			.contains(projectName)
			.closest("[data-testid=sellos-project-row]")
			.should("contain", rera)
			.find("[data-testid=sellos-project-row-units]")
			.should("contain", "2 available");
	});

	it("an agent edits a unit and every status change is logged", () => {
		cy.signInFresh("agent");
		cy.intercept("POST", "**/api/method/sellos.inventory.api.save_unit").as("saveUnit");
		cy.intercept("POST", "**/api/method/sellos.inventory.api.get_project*").as("getProject");
		cy.visit("/sellos/inventory/projects");
		cy.getByTestId("project-row").contains(projectName).click();
		cy.wait("@getProject");
		row("1201").find("[data-testid=sellos-unit-status]").select("Held");
		cy.wait("@saveUnit").its("response.statusCode").should("eq", 200);
		cy.wait("@getProject");
		row("1201").find("[data-testid=sellos-unit-status]").select("Sold");
		cy.wait("@saveUnit");
		cy.wait("@getProject");
		const lines = () => row("1201").find("[data-testid=sellos-unit-log-line]");
		lines().should("have.length", 3);
		lines().eq(0).should("contain", "Added as Available");
		lines().eq(1).should("contain", "Available to Held");
		lines()
			.eq(2)
			.should("contain", "Held to Sold")
			.and("contain", "sos_test_agent@example.com");

		row("1202").find("[data-testid=sellos-unit-edit]").click();
		cy.getByTestId("unit-form-parking").clear().type("2");
		cy.getByTestId("unit-form").submit();
		cy.wait("@saveUnit").its("response.statusCode").should("eq", 200);
		cy.wait("@getProject");
		row("1202").find("[data-testid=sellos-unit-detail]").should("contain", "2 parking");
		row("1202").find("[data-testid=sellos-unit-log-line]").should("have.length", 1);
	});

	it("an agent records a secondary property and holds it", () => {
		cy.signInFresh("agent");
		cy.intercept("POST", "**/api/method/sellos.inventory.api.save_property").as(
			"saveProperty"
		);
		cy.intercept("POST", "**/api/method/sellos.inventory.api.list_properties*").as(
			"listProperties"
		);
		cy.visit("/sellos/inventory/properties");
		cy.wait("@listProperties");
		cy.getByTestId("properties-new").click();
		cy.getByTestId("property-form-title").type(`Gate Inventory Flat ${tag}`);
		cy.getByTestId("property-form-type").select("Apartment");
		cy.getByTestId("property-form-configuration").select("3 BHK");
		cy.getByTestId("property-form-area").type("1180");
		cy.getByTestId("property-form-floor").type("7");
		cy.getByTestId("property-form-parking").clear().type("2");
		cy.getByTestId("property-form-locality").type("Bandra");
		cy.getByTestId("property-form").submit();
		cy.wait("@saveProperty").its("response.statusCode").should("eq", 200);
		cy.wait("@listProperties");
		const flat = () =>
			cy.contains("[data-testid=sellos-property-row]", `Gate Inventory Flat ${tag}`);
		flat().find("[data-testid=sellos-property-detail]").should("contain", "1180 sq ft");
		flat().find("[data-testid=sellos-property-status]").select("Held");
		cy.wait("@saveProperty").its("response.statusCode").should("eq", 200);
		cy.wait("@listProperties");
		flat().find("[data-testid=sellos-property-log-line]").should("have.length", 2);
		flat()
			.find("[data-testid=sellos-property-log-line]")
			.eq(1)
			.should("contain", "Available to Held");
	});

	it("a channel partner, a client and the platform admin cannot open or call inventory", () => {
		["channel_partner", "client", "platform_admin"].forEach((role) => {
			cy.signInFresh(role);
			cy.visit("/sellos/inventory/projects");
			cy.getByTestId("no-access").should("be.visible");
			cy.getByTestId("projects-page").should("not.exist");
			cy.getByTestId("nav-projects").should("not.exist");
			cy.visit("/sellos/inventory/properties");
			cy.getByTestId("no-access").should("be.visible");
			cy.apiAs("sellos.inventory.api.list_projects").then((res) => {
				expect(res.status, `${role} is refused by the API`).to.be.oneOf([401, 403]);
			});
		});
	});
});
