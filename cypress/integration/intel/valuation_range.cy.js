// SOS-P3-09: the valuation range of a known building, against the real server. The building and its six
// registered sales come from sellos.tests.ui_fixtures.seed_market_valuation, which uses the production code, and
// are removed afterwards (SOS-SETUP-24). Worked by hand for a carpet area of 1,000 sq ft: the six rates are 19000,
// 20000, 21000, 22000, 23000 and 24000, so the 25th percentile is 20250, the median 21500 and the 75th percentile
// 22750 a sq ft, that is Rs 2,02,50,000, Rs 2,15,00,000 and Rs 2,27,50,000. The market profile building of
// seed_market_profile has only three sales, so its valuation is a refusal.
context("SOS-P3-09: the valuation range", () => {
	const openProfile = (name) => {
		cy.visit("/sellos/inventory/buildings");
		cy.getByTestId("building-row")
			.contains(name)
			.closest("[data-testid=sellos-building-row]")
			.find("[data-testid=sellos-row-menu-button]")
			.click();
		cy.contains('[role="menuitem"]', "Market profile").click();
		cy.getByTestId("market-page").should("be.visible");
	};

	afterEach(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_gate_market");
	});

	it("an agent gets a low, middle and high range with its method and comparables", () => {
		cy.bench("sellos.tests.ui_fixtures.seed_market_valuation").then((made) => {
			cy.signInFresh("agent");
			openProfile(made.name);
			cy.getByTestId("market-valuation-area").type("1000");
			cy.getByTestId("market-valuation-run").click();
			cy.getByTestId("market-valuation-low").should("contain", "2,02,50,000");
			cy.getByTestId("market-valuation-middle").should("contain", "2,15,00,000");
			cy.getByTestId("market-valuation-high").should("contain", "2,27,50,000");
			cy.getByTestId("market-valuation-count").should("contain", "6");
			cy.getByTestId("market-valuation-row").should("have.length", 6);
			cy.getByTestId("market-valuation-method")
				.should("contain", "25th percentile")
				.and("contain", "median");
			cy.getByTestId("market-valuation-refusal").should("not.exist");
		});
	});

	it("too few comparables gives a clear refusal and no range", () => {
		cy.bench("sellos.tests.ui_fixtures.seed_market_profile").then((made) => {
			cy.signInFresh("agent");
			openProfile(made.name);
			cy.getByTestId("market-valuation-area").type("800");
			cy.getByTestId("market-valuation-run").click();
			cy.getByTestId("market-valuation-refusal")
				.should("contain", "Only 3 comparable sales found")
				.and("contain", "at least 5");
			cy.getByTestId("market-valuation-low").should("not.exist");
			cy.getByTestId("market-valuation-method").should("contain", "At least 5 sales");
		});
	});

	it("a missing carpet area is asked for, not worked out", () => {
		cy.bench("sellos.tests.ui_fixtures.seed_market_profile").then((made) => {
			cy.signInFresh("agent");
			openProfile(made.name);
			cy.getByTestId("market-valuation-run").click();
			cy.getByTestId("market-valuation-error").should("contain", "carpet area");
			cy.getByTestId("market-valuation-low").should("not.exist");
		});
	});
});
