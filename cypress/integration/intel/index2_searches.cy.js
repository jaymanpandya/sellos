// SOS-P3-15: the Index II searches list, against the real server after a fixture run of the adapter on its
// saved responses (ui_fixtures.use_index2_fixture): no test calls LegiScore.
context("SOS-P3-15: the Index II searches list", () => {
	const PATH = "/sellos/control/market-data";

	before(() => {
		cy.bench("sellos.tests.ui_fixtures.use_index2_fixture");
	});
	after(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_index2_fixture");
	});

	it("says Not searched for a timed out year and Truncated for a result at the 25 document cap", () => {
		cy.signInFresh("platform_admin");
		cy.visit(PATH);
		cy.getByTestId("index2-list").should("be.visible");
		cy.getByTestId("index2-row")
			.filter(":contains('Fixture Tower Pune'):contains('FX-201')")
			.should("have.attr", "data-coverage", "Not searched")
			.and("not.contain", "Complete");
		cy.getByTestId("index2-row")
			.filter(":contains('Fixture Tower Mumbai')")
			.should("have.attr", "data-coverage", "Truncated")
			.and("contain", "25")
			.and("not.contain", "Complete");
		cy.getByTestId("index2-row")
			.filter(":contains('FX-202')")
			.should("have.attr", "data-coverage", "Complete");
		cy.get("body").should("not.contain", "Fixture Buyer").and("not.contain", "Fixture Seller");
	});
});
