// SOS-P4-07: comparables and the valuation range on a listing and on a mandate, for a known building. The building,
// its three registered sales, a property of 800 sq ft in it, a Direct listing of the property and a seller with a
// Draft mandate on it come from sellos.tests.ui_fixtures.seed_attached_comparables (the production APIs) and are
// removed afterwards. With three sales the valuation is refused (five are needed), and with the data licence switch
// Off nothing about comparables shows on either screen.
context("SOS-P4-07: comparables on listings and mandates", () => {
	let made;

	beforeEach(() => {
		cy.bench("sellos.tests.ui_fixtures.seed_attached_comparables").then((data) => {
			made = data;
		});
	});

	afterEach(() => {
		cy.bench("sellos.tests.ui_fixtures.set_comparables_licence", { on: 1 });
		cy.bench("sellos.tests.ui_fixtures.remove_gate_attached");
	});

	const openListingComparables = () => {
		cy.visit("/sellos/inventory/listings");
		cy.get(`[data-testid="sellos-listing-row"][data-title="${made.listing}"]`)
			.find('[data-testid="sellos-row-menu-button"]')
			.click();
		cy.contains('[role="menuitem"]', "Comparables and valuation").click();
	};

	it("an agent sees the comparables of the building on the listing and each links to its building", () => {
		cy.signInFresh("agent");
		openListingComparables();
		cy.getByTestId("attached").should("be.visible");
		cy.getByTestId("attached-subject")
			.should("contain", made.name)
			.and("contain", "800 sq ft");
		cy.getByTestId("attached-row").should("have.length", 3);
		cy.getByTestId("attached-row").should("contain", "Floor 5");
		cy.getByTestId("attached-refusal").should("contain", "Only 3 comparable sales found");
		cy.getByTestId("attached-low").should("not.exist");
		cy.getByTestId("attached-method").should("contain", "At least 5 sales are needed");
		cy.getByTestId("attached-row").first().find("a").first().click();
		cy.getByTestId("market-page").should("be.visible");
		cy.getByTestId("record-title").should("contain", made.name);
	});

	it("an agent sees the same comparables on the mandate", () => {
		cy.signInFresh("agent");
		cy.visit(`/sellos/crm/mandates/${made.mandate}`);
		cy.getByTestId("attached").should("be.visible");
		cy.getByTestId("attached-subject").should("contain", made.name);
		cy.getByTestId("attached-row").should("have.length", 3);
		cy.getByTestId("attached-refusal").should("be.visible");
	});

	it("with the data licence switch Off the comparables are hidden on both screens", () => {
		cy.bench("sellos.tests.ui_fixtures.set_comparables_licence", { on: 0 });
		cy.signInFresh("agent");
		cy.visit(`/sellos/crm/mandates/${made.mandate}`);
		cy.getByTestId("mandate-title").should("be.visible");
		cy.getByTestId("attached").should("not.exist");
		cy.getByTestId("attached-row").should("not.exist");
		cy.visit("/sellos/inventory/listings");
		cy.get(`[data-testid="sellos-listing-row"][data-title="${made.listing}"]`)
			.find('[data-testid="sellos-row-menu-button"]')
			.click();
		cy.contains('[role="menuitem"]', "Change history").should("be.visible");
		cy.contains('[role="menuitem"]', "Comparables and valuation").should("not.exist");
	});
});
