// SOS-P3-08: the market profile of a known building, against the real server. The building, its platform
// building, its three registered sales (40, 200 and 500 days old) and its ready reckoner rate come from
// sellos.tests.ui_fixtures.seed_market_profile, which uses the production code, and are removed afterwards
// (SOS-SETUP-24). Worked by hand: the last 12 months hold two sales (20000 and 22000 a sq ft, median 21000),
// the year before one (16000); the reckoner rate is 18000, so the market is +16.67 percent against it; the
// primary sale is 20000 and the resale median 19000, so resale is -5.00 percent against primary.
context("SOS-P3-08: the market profile", () => {
	let made;

	beforeEach(() => {
		cy.bench("sellos.tests.ui_fixtures.seed_market_profile").then((data) => {
			made = data;
		});
	});

	afterEach(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_gate_market");
	});

	it("an agent opens a building's profile and every figure opens the sales behind it", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos/inventory/buildings");
		cy.getByTestId("building-row")
			.contains(made.name)
			.closest("[data-testid=sellos-building-row]")
			.find("[data-testid=sellos-row-menu-button]")
			.click();
		cy.contains('[role="menuitem"]', "Market profile").click();
		cy.getByTestId("market-page").should("be.visible");
		cy.getByTestId("record-title").should("contain", made.name);
		cy.getByTestId("market-stats").should("contain", "3").and("contain", "+31.25 percent");
		// the trend and the volume
		cy.getByTestId("market-period").should("have.length", 5);
		cy.getByTestId("market-period").eq(0).should("contain", "21,000 a sq ft");
		cy.getByTestId("market-period").eq(0).should("contain", "Rs 3,80,00,000");
		cy.getByTestId("market-period").eq(1).should("contain", "16,000 a sq ft");
		cy.getByTestId("market-period").eq(0).should("contain", "+31.25 percent");
		cy.getByTestId("market-trend-summary").should("contain", "3 sales in all");
		// resale against primary
		cy.getByTestId("market-kind").should("have.length", 2);
		cy.getByTestId("market-difference").should("contain", "-5.00 percent");
		// price against the ready reckoner
		cy.getByTestId("market-reckoner-rate").should("contain", "Rs 18,000 a sq ft");
		cy.getByTestId("market-premium").should("contain", "+16.67 percent");
		cy.getByTestId("market-reckoner-record").should("contain", "from the file fixture.csv");
		// the comparables, then each figure's link
		cy.getByTestId("market-row").should("have.length", 3);
		cy.getByTestId("market-period").eq(1).click();
		cy.getByTestId("market-row").should("have.length", 1);
		cy.getByTestId("market-row").should("contain", "Floor 5");
		cy.getByTestId("market-total").should("contain", "1 sale");
		cy.getByTestId("market-period").eq(0).click();
		cy.getByTestId("market-row").should("have.length", 2);
		cy.getByTestId("market-kind").eq(0).click();
		cy.getByTestId("market-row").should("have.length", 1);
		cy.getByTestId("market-row").should("contain", "Agreement for Sale");
		cy.getByTestId("market-rate-link").click();
		cy.getByTestId("market-row").should("have.length", 2);
		cy.getByTestId("market-volume").click();
		cy.getByTestId("market-row").should("have.length", 3);
	});

	it("the comparables are filtered by area, floor, date and type", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos/inventory/buildings");
		cy.getByTestId("building-row")
			.contains(made.name)
			.closest("[data-testid=sellos-building-row]")
			.find("[data-testid=sellos-row-menu-button]")
			.click();
		cy.contains('[role="menuitem"]', "Market profile").click();
		cy.getByTestId("market-row").should("have.length", 3);
		cy.getByTestId("market-min-area").type("700");
		cy.getByTestId("market-apply").click();
		cy.getByTestId("market-row").should("have.length", 2);
		cy.getByTestId("market-clear").click();
		cy.getByTestId("market-row").should("have.length", 3);
		cy.getByTestId("market-min-floor").type("5");
		cy.getByTestId("market-max-floor").type("14");
		cy.getByTestId("market-apply").click();
		cy.getByTestId("market-row").should("have.length", 2);
		cy.getByTestId("market-max-floor").clear().type("5");
		cy.getByTestId("market-apply").click();
		cy.getByTestId("market-row").should("have.length", 1);
		cy.getByTestId("market-clear").click();
		cy.getByTestId("market-kind-filter").select("Resale");
		cy.getByTestId("market-apply").click();
		cy.getByTestId("market-row").should("have.length", 2);
		cy.getByTestId("market-clear").click();
		cy.getByTestId("market-row").should("have.length", 3);
		cy.getByTestId("market-from").type("2000-01-01");
		cy.getByTestId("market-to").type("2000-12-31");
		cy.getByTestId("market-apply").click();
		cy.getByTestId("market-row").should("not.exist");
		cy.getByTestId("market-total").should("contain", "0 sales");
	});

	it("a building that is not linked to market data says so", () => {
		cy.signInFresh("company_admin");
		cy.bench("sellos.tests.ui_fixtures.seed_building_review").then((other) => {
			cy.visit("/sellos/inventory/buildings");
			cy.getByTestId("building-row")
				.contains(other.first)
				.closest("[data-testid=sellos-building-row]")
				.find("[data-testid=sellos-row-menu-button]")
				.click();
			cy.contains('[role="menuitem"]', "Market profile").click();
			cy.getByTestId("market-unlinked").should("contain", "not linked to market data");
			cy.getByTestId("market-trend").should("not.exist");
			cy.bench("sellos.tests.ui_fixtures.remove_gate_buildings");
		});
	});
});
