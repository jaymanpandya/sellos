// A permission error never offers Try again; a server error does. The Campaign forms page is the sample:
// its list call is answered with each error, and the shared LoadError shows what the page would.
context("LoadError: no Try again for a permission error", () => {
	const answer = (statusCode, body) => {
		cy.intercept("POST", "**/sellos.crm.campaign_forms.list_campaign_forms*", {
			statusCode,
			body,
		}).as("list");
		cy.visit("/sellos/campaign-forms");
		cy.wait("@list");
	};

	beforeEach(() => {
		cy.signInFresh("company_admin");
	});

	it("shows a plain no access message and no retry link for a 403", () => {
		answer(403, { exc_type: "PermissionError" });
		cy.getByTestId("campaign-forms-error").should("be.visible");
		cy.getByTestId("no-access-message").should("contain", "You do not have access");
		cy.getByTestId("campaign-forms-error").should("not.contain", "Try again");
	});

	it("offers Try again for a server error", () => {
		answer(500, { exc_type: "ValidationError" });
		cy.getByTestId("campaign-forms-error").should("contain", "Try again");
		cy.getByTestId("no-access-message").should("not.exist");
	});
});
