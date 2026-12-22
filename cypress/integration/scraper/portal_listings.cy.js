// SOS-P6-08: the review queue of listings read from the property portals, and the source switches, against the
// real server. The candidates come from sellos.tests.ui_fixtures.seed_portal_candidates (the production adapter
// reading a saved page, then the production queue function) and are removed afterwards. No portal is called.
context("SOS-P6-08: portal listings", () => {
	let made;

	beforeEach(() => {
		cy.bench("sellos.tests.ui_fixtures.seed_portal_candidates").then((data) => {
			made = data;
		});
	});

	afterEach(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_portal_candidates");
	});

	const openCandidate = (text) => {
		cy.getByTestId("candidate-row").contains(text).click();
		cy.getByTestId("candidate-form").should("be.visible");
	};

	it("an agent approves a candidate as a draft listing and it is not published", () => {
		cy.signInFresh("agent");
		cy.intercept("POST", "**/api/method/sellos.scraper.api.approve_listing_candidate*").as(
			"approve"
		);
		cy.visit("/sellos/inventory/portal-listings");
		cy.getByTestId("candidate-row").should("have.length.at.least", 2);
		openCandidate(made.titles[0]);
		cy.getByTestId("candidate-sighting").should("have.length", 2);
		cy.getByTestId("candidate-approve-listing").click();
		cy.wait("@approve").its("response.statusCode").should("eq", 200);
		cy.getByTestId("portal-notice").should(
			"contain",
			"Draft listing made. It is not published."
		);
		cy.getByTestId("candidate-row").should("not.contain", made.titles[0]);
		cy.getByTestId("tab-Approved").click();
		cy.getByTestId("candidate-row").contains(made.titles[0]).should("be.visible");
	});

	it("an agent rejects a candidate and it leaves the review tab", () => {
		cy.signInFresh("agent");
		cy.intercept("POST", "**/api/method/sellos.scraper.api.reject_listing_candidate*").as(
			"reject"
		);
		cy.visit("/sellos/inventory/portal-listings");
		openCandidate(made.titles[1]);
		cy.getByTestId("candidate-reject").click();
		cy.wait("@reject").its("response.statusCode").should("eq", 200);
		cy.getByTestId("portal-notice").should("contain", "Candidate rejected.");
		cy.getByTestId("candidate-row").should("not.contain", made.titles[1]);
		cy.getByTestId("tab-Rejected").click();
		cy.getByTestId("candidate-row").contains(made.titles[1]).should("be.visible");
	});

	it("a company admin switches a portal on and sets its limits", () => {
		cy.signInFresh("company_admin");
		cy.intercept("POST", "**/api/method/sellos.scraper.api.save_scraper_source*").as("save");
		cy.visit("/sellos/inventory/portal-listings");
		cy.getByTestId("tab-Sources").click();
		cy.getByTestId("source-row").should("have.length", 4);
		cy.getByTestId("source-row").filter("[data-key=housing]").click();
		cy.getByTestId("source-form").should("be.visible");
		cy.getByTestId("source-enabled").check({ force: true });
		cy.getByTestId("source-run-cap").clear().type("12");
		cy.getByTestId("source-save").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.getByTestId("portal-notice").should("contain", "Source saved.");
		cy.getByTestId("source-row")
			.filter("[data-key=housing]")
			.find("[data-testid=sellos-source-state]")
			.should("contain", "On");
		// leave every portal Off, as it was
		cy.getByTestId("source-row").filter("[data-key=housing]").click();
		cy.getByTestId("source-enabled").uncheck({ force: true });
		cy.getByTestId("source-save").click();
		cy.wait("@save");
	});

	it("a company admin saves the schedule and the areas and a proxy is never shown", () => {
		cy.signInFresh("company_admin");
		cy.intercept("POST", "**/api/method/sellos.scraper.api.save_scraper_settings*").as("save");
		cy.intercept("POST", "**/api/method/sellos.scraper.api.get_scraper_panel*").as("panel");
		cy.visit("/sellos/inventory/portal-listings");
		// the page loads the settings into the form once; open the form only after that has landed
		cy.wait("@panel");
		cy.getByTestId("portal-settings").click();
		cy.getByTestId("scraper-settings-form").should("be.visible");
		cy.getByTestId("scraper-frequency").select("Weekly");
		cy.getByTestId("scraper-frequency").should("have.value", "Weekly");
		cy.getByTestId("scraper-proxy").type("http://proxy.example.test:8080");
		cy.getByTestId("scraper-settings-save").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.getByTestId("portal-notice").should("contain", "Settings saved.");
		// the page reloads the settings after a save; wait for it before reopening the form
		cy.wait("@panel");
		cy.getByTestId("portal-settings").click();
		cy.getByTestId("scraper-frequency").should("have.value", "Weekly");
		cy.getByTestId("scraper-proxy").should("have.value", "");
		cy.getByTestId("scraper-proxy-clear").should("exist");
		// put it back: Nightly, and no proxy
		cy.getByTestId("scraper-frequency").select("Nightly");
		cy.getByTestId("scraper-proxy-clear").check({ force: true });
		cy.getByTestId("scraper-settings-save").click();
		cy.wait("@save");
	});

	it("an agent does not see the sources or the settings", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos/inventory/portal-listings");
		cy.getByTestId("candidate-row").should("have.length.at.least", 1);
		cy.getByTestId("tab-Sources").should("not.exist");
		cy.getByTestId("portal-settings").should("not.exist");
	});

	it("an agent and a company admin see Run now, and it says when no portal is on", () => {
		for (const who of ["agent", "company_admin"]) {
			cy.signInFresh(who);
			cy.intercept("POST", "**/api/method/sellos.scraper.api.run_scraper_now*").as("run");
			cy.visit("/sellos/inventory/portal-listings");
			cy.getByTestId("portal-run-now").should("be.visible").click();
			cy.wait("@run").its("response.statusCode").should("eq", 200);
			cy.getByTestId("portal-notice").should("contain", "No portal is switched on");
		}
	});
});
