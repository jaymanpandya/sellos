// SOS-P3-14: the Market data source panel, against the real server with the market data source switched to its
// saved responses (ui_fixtures.use_legiscore_fixture): no test calls LegiScore. The key is a fake one.
context("SOS-P3-14: the Market data source panel", () => {
	const KEY = "fake-legiscore-key-Zq93xk7M";
	const PATH = "/sellos/control/market-data";

	beforeEach(() => {
		cy.bench("sellos.tests.ui_fixtures.use_legiscore_fixture");
	});
	afterEach(() => {
		cy.visit("/sellos");
		cy.bench("sellos.tests.ui_fixtures.remove_legiscore_fixture");
	});

	const open = () => {
		cy.signInFresh("platform_admin");
		cy.visit(PATH);
		cy.getByTestId("market-data-key-card").should("be.visible");
	};
	const type = (id, value) => cy.getByTestId(id).clear().type(value);

	it("enters a key, shows it only masked, reads the balance, sets the limits and confirms a spend", () => {
		open();
		cy.getByTestId("market-data-key-state").should("contain", "No key is saved");
		type("market-data-key-input", KEY);
		cy.getByTestId("market-data-key-save").click();
		cy.getByTestId("market-data-key-masked").should("have.text", `********${KEY.slice(-4)}`);
		cy.getByTestId("market-data-key-input").should("have.value", "");
		cy.reload();
		cy.getByTestId("market-data-key-masked").should("have.text", `********${KEY.slice(-4)}`);
		cy.get("body").should("not.contain", KEY);

		cy.getByTestId("market-data-refresh").click();
		cy.getByTestId("market-data-balance").should("contain", "480");
		cy.getByTestId("market-data-spendable").should("contain", "450");
		cy.getByTestId("market-data-read-at").should("not.contain", "Not read");

		type("market-data-budget", "100");
		type("market-data-cap", "10");
		type("market-data-per-search", "4");
		cy.getByTestId("market-data-limits-save").click();
		cy.getByTestId("market-data-month-spend").should("contain", "0");

		type("market-data-district", "Pune");
		type("market-data-village", "Wakad");
		type("market-data-survey", "11");
		type("market-data-count", "3");
		cy.getByTestId("market-data-estimate").click();
		cy.getByTestId("market-data-refusal").should("contain", "per run cap of 10");
		cy.getByTestId("market-data-confirm").should("not.exist");

		type("market-data-count", "2");
		cy.getByTestId("market-data-estimate").click();
		cy.getByTestId("market-data-confirm-credits").should("contain", "8 credits");
		cy.getByTestId("market-data-cancel").click();
		cy.getByTestId("market-data-confirm").should("not.exist");
		cy.getByTestId("market-data-month-spend").should("contain", "0");

		cy.getByTestId("market-data-estimate").click();
		cy.getByTestId("market-data-confirm-run").click();
		cy.getByTestId("market-data-done").should("contain", "2 search(es) submitted, 8 credits");
		cy.getByTestId("market-data-month-spend").should("contain", "8");
	});

	it("shows a company admin no access and no setting", () => {
		cy.signInFresh("company_admin");
		cy.visit(PATH);
		cy.getByTestId("no-access").should("be.visible");
		cy.get("body").should("not.contain", "API key");
		cy.get("body").should("not.contain", "Spendable");
	});
});
