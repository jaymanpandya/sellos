// SOS-LOOP: the What's new page lists finished tasks for the Company Admin, and no other role has the link.
context("What's new", () => {
	it("opens from the sidebar for a Company Admin and answers the list", () => {
		cy.signInFresh("company_admin");
		cy.intercept("POST", "**/sellos.crm.whats_new.list_whats_new*").as("list");
		cy.visit("/sellos/company/whats-new");
		cy.wait("@list").its("response.statusCode").should("eq", 200);
		cy.getByTestId("whats-new-page").should("be.visible");
		cy.getByTestId("nav").contains("a", "What's new").should("exist");
		cy.getByTestId("whats-new-error").should("not.exist");
	});

	it("is not in the sidebar of an agent, who gets the no access page", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos/company/whats-new");
		cy.getByTestId("no-access").should("exist");
		cy.getByTestId("nav").should("not.contain", "What's new");
	});
});
