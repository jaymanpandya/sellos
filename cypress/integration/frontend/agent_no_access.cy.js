// SOS-AGENT-1: a page whose data is refused to the signed in role shows the No access page, never the page frame with a
// refusal line under it. An Agent on Deals and Commission, a Sales Manager on Mandates, and the Agent's own Reports.
context("SOS-AGENT-1: the No access page", () => {
	const REFUSAL = /You do not have access to this\./;

	[
		["agent", "/sellos/crm/deals", "deals-page", "deal-new"],
		["agent", "/sellos/crm/commission", "commission-page", "commission-rate-new"],
		["agent", "/sellos/crm/commission", "commission-page", "commission-export-open"],
		["sales_manager", "/sellos/crm/deals", "deals-page", "deal-new"],
		["sales_manager", "/sellos/crm/mandates", "mandates-page", "mandate-new"],
	].forEach(([role, path, frame, button]) => {
		it(`shows ${role} the No access page on ${path}, with no page frame and no buttons`, () => {
			cy.signInFresh(role);
			cy.visit(path);
			cy.getByTestId("no-access").should("be.visible");
			cy.getByTestId(frame).should("not.exist");
			cy.getByTestId(button).should("not.exist");
			cy.getByTestId("no-access-message").should("not.exist");
			cy.contains(REFUSAL).should("not.exist");
		});
	});

	it("still shows a Company Admin the Deals page and its buttons", () => {
		cy.signInFresh("company_admin");
		cy.visit("/sellos/crm/deals");
		cy.getByTestId("deals-page").should("be.visible");
		cy.getByTestId("deal-new").should("be.visible");
		cy.getByTestId("no-access").should("not.exist");
	});

	it("shows an Agent the Reports page, with their own pipeline reports only", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos/reports");
		cy.getByTestId("reports-page").should("be.visible");
		cy.getByTestId("no-access").should("not.exist");
		cy.optionTexts("reports-report").should("include.members", [
			"Leads by source",
			"My deals and my share",
		]);
		cy.optionTexts("reports-report").should("not.include.members", [
			"Call cost by agent",
			"Deals by agent",
		]);
	});
});
