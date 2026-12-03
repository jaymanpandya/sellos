// SOS-P3-16: the RERA check schedule and a project's dated snapshots, against the real server after a fixture run
// of the adapter on its saved responses (ui_fixtures.use_rera_fixture): no test calls LegiScore.
context("SOS-P3-16: the RERA check schedule and snapshots", () => {
	const PATH = "/sellos/control/market-data";

	before(() => {
		cy.bench("sellos.tests.ui_fixtures.use_rera_fixture");
	});
	after(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_rera_fixture");
	});

	it("saves a weekly schedule and shows a project with two dated snapshots that cannot be edited", () => {
		cy.signInFresh("platform_admin");
		cy.visit(PATH);
		cy.getByTestId("rera-schedule-card").should("be.visible");
		cy.getByTestId("rera-schedule").should("have.value", "Off");
		cy.getByTestId("rera-schedule").select("Weekly");
		cy.getByTestId("rera-schedule-save").click();
		cy.getByTestId("rera-schedule-done").should("contain", "Weekly");
		cy.reload();
		cy.getByTestId("rera-schedule").should("have.value", "Weekly");

		cy.getByTestId("rera-row")
			.filter(":contains('Fixture Heights')")
			.should("have.attr", "data-snapshots", "2")
			.and("contain", "P51800009901");
		cy.getByTestId("rera-snapshot")
			.filter(":contains('Fixture Heights')")
			.should("have.length", 2)
			.first()
			.should("contain", "2026-11-23")
			.and("contain", "70");
		cy.getByTestId("rera-snapshot")
			.filter(":contains('Fixture Heights')")
			.last()
			.should("contain", "2026-11-30")
			.and("contain", "78");
		// A snapshot has no edit or delete control.
		cy.getByTestId("rera-snapshot")
			.find("button, input, select, textarea, a")
			.should("not.exist");
	});
});
