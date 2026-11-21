// An unknown path under /sellos shows a page not found screen with a way back to Home. The global
// support file already fails a spec on any undeclared console error.
context("SOS-FIX-1: unknown path under /sellos", () => {
	["platform_admin", "company_admin", "agent", "channel_partner", "client", "basic"].forEach(
		(role) => {
			it(`${role} sees the page not found screen and can go Home`, () => {
				cy.signInFresh(role);
				cy.visit("/sellos/does/not/exist");
				cy.getByTestId("app-shell").should("be.visible");
				cy.getByTestId("not-found").should("be.visible").and("contain", "Page not found");
				cy.getByTestId("not-found-home").click();
				// Home opens /sellos; a user with no SellOS role is then told there is nothing for them.
				if (role === "basic") cy.getByTestId("no-access").should("be.visible");
				else cy.location("pathname").should("match", /^\/sellos\/?$/);
				// Let the Home screen replace the not found screen, so no request is cut off by the end of the test.
				cy.getByTestId("not-found").should("not.exist");
			});
		}
	);
});
