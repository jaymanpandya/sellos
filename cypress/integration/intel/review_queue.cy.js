// SOS-P3-17: the review queue of figures read from LegiScore's PDFs, against the real server after the fixture
// made three waiting figures from saved responses (ui_fixtures.use_review_fixture): no test calls LegiScore.
context("SOS-P3-17: approving and correcting extracted figures", () => {
	const PATH = "/sellos/control/market-data/review";

	before(() => {
		cy.bench("sellos.tests.ui_fixtures.use_review_fixture");
	});
	after(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_review_fixture");
	});

	it("corrects one figure, approves another and rejects a third, and only approved figures are rolled up", () => {
		cy.signInFresh("platform_admin");
		cy.visit(PATH);
		cy.getByTestId("review-queue").should("be.visible");
		cy.getByTestId("review-row").should("have.length", 3);
		// The source PDF of the chosen figure is beside the queue, and each waiting figure shows its confidence
		// and its extractor.
		cy.getByTestId("review-pdf").should("have.attr", "href").and("include", "/private/files/");
		cy.getByTestId("review-row")
			.first()
			.within(() => {
				cy.getByTestId("review-confidence").should("contain", "90%");
				cy.getByTestId("review-extractor").should("contain", "Fake extractor");
			});
		cy.getByTestId("review-buildings-empty").should("be.visible");

		const choose = (text, item) => {
			cy.getByTestId("review-row")
				.filter(`:contains('${text}')`)
				.find('[data-testid="sellos-row-menu-button"]')
				.click();
			cy.contains('[role="menuitem"]', item).click();
		};

		// Correct the first abstract: the consideration was misread.
		choose("Rs 95,00,000", "Correct");
		cy.getByTestId("review-field-consideration").clear().type("9400000");
		cy.getByTestId("review-correct-save").click();
		cy.getByTestId("review-correct-form").should("not.exist");
		cy.getByTestId("review-row").should("have.length", 2);

		// Approve the second abstract.
		choose("Rs 1,05,00,000", "Approve");
		cy.getByTestId("review-row").should("have.length", 1);

		// Reject the disclosure.
		choose("Sold 70", "Reject");
		cy.getByTestId("review-empty").should("be.visible");

		// Each action is saved and logged.
		cy.getByTestId("review-reviewed-row").should("have.length", 3);
		cy.getByTestId("review-reviewed-row")
			.filter(":contains('Rs 94,00,000')")
			.should("have.attr", "data-status", "Approved")
			.and("contain", "Queued, Corrected");
		cy.getByTestId("review-reviewed-row")
			.filter(":contains('Rs 1,05,00,000')")
			.should("contain", "Queued, Approved");
		cy.getByTestId("review-reviewed-row")
			.filter(":contains('Sold 70')")
			.should("have.attr", "data-status", "Rejected")
			.and("contain", "Queued, Rejected");

		// Only the approved figures are in the building roll up, and the rejected one is in no project.
		cy.getByTestId("review-building")
			.should("have.length", 1)
			.and("have.attr", "data-building", "Fixture Tower Pune")
			.and("contain", "Rs 1,99,00,000");
		cy.getByTestId("review-projects-empty").should("be.visible");
		cy.reload();
		cy.getByTestId("review-building")
			.should("have.length", 1)
			.and("contain", "Rs 1,99,00,000");
	});

	it("shows an agent the no access page and none of the figures", () => {
		cy.signInFresh("agent");
		cy.visit(PATH);
		cy.getByTestId("no-access").should("be.visible");
		cy.get("body").should("not.contain", "Fake extractor");
		cy.get("body").should("not.contain", "Fixture Tower Pune");
	});
});
