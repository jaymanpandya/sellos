// SOS-FIX-1: an unknown path under /sellos shows a page not found screen inside the shell, for every
// role. A console error fails the test (cypress/support/e2e.js).
context("SOS-FIX-1: page not found", () => {
	["platform_admin", "company_admin", "agent", "channel_partner", "client", "basic"].forEach(
		(role) => {
			it(`shows the not found screen and a way home for ${role}`, () => {
				cy.signInFresh(role);
				cy.visit("/sellos/does/not/exist");
				cy.getByTestId("not-found").should("be.visible").and("contain", "Page not found");
				cy.getByTestId("no-access").should("not.exist");
				cy.getByTestId("not-found-home")
					.should("have.attr", "href")
					.and("match", /^\/sellos\/?$/);
				cy.getByTestId("not-found-home").click();
				if (role === "basic") {
					// A user with no SellOS role is sent on to the no access page from Home.
					cy.getByTestId("no-access").should("be.visible");
				} else {
					cy.location("pathname").should("match", /^\/sellos\/?$/);
					cy.getByTestId("home").should("be.visible");
				}
				cy.getByTestId("not-found").should("not.exist");
			});
		}
	);
});
