// Story 19: who sees what. Seven people (a visitor who is not signed in, a Client, a Channel Partner, an
// Agent, a Sales Manager, a Company Admin and the Platform Admin) each type the same ten addresses. What
// each person may open is in story19.json ("opens"); every other address must refuse, and the story
// asserts the refusal on screen. Nothing is made or changed: the story only looks.
import {
	begin,
	act,
	say,
	mustNotSee,
	typeAddress,
	showAddress,
	end,
	setVars,
} from "../support/walk";
import story from "./story19.json";

describe("Story 19: who sees what", () => {
	it("walks the whole story", () => {
		begin(
			story,
			{},
			{ steps: story.acts.length * (story.addresses.length + 2) + story.acts.length - 1 }
		);
		for (const { role } of story.acts) {
			act(role);
			cy.then(() => setVars({ name: "", path: "" }));
			if (role !== "guest") cy.get('[data-testid="sellos-app-shell"]').should("be.visible");
			say("intro");
			for (const address of story.addresses) {
				const opens = story.opens[role].includes(address.key);
				cy.then(() => setVars({ name: address.name, path: address.path }));
				typeAddress(address.path);
				if (role === "guest") {
					mustNotSee(
						"login",
						() => {
							cy.location("pathname").should("eq", "/login");
							cy.get("#login_email").should("be.visible");
						},
						"#login_email"
					);
				} else if (address.key === "desk") {
					if (opens) {
						cy.location("pathname").should("eq", "/desk");
						cy.get('[data-testid="sellos-app-shell"]').should("not.exist");
						showAddress(address.path);
						say("desk_opens");
					} else {
						cy.location("pathname").should("eq", "/sellos");
						cy.get('[data-testid="sellos-app-shell"]').should("be.visible");
						showAddress(address.path);
						mustNotSee(
							"desk_home",
							() => cy.get('[data-testid="sellos-app-shell"]').should("be.visible"),
							"@app-shell"
						);
					}
				} else if (opens) {
					cy.get(`[data-testid="sellos-${address.marker}"]`).should("be.visible");
					cy.get('[data-testid="sellos-no-access"]').should("not.exist");
					showAddress(address.path);
					say("opens", `@${address.marker}`);
				} else {
					cy.get('[data-testid="sellos-no-access"]').should("be.visible");
					cy.get(`[data-testid="sellos-${address.marker}"]`).should("not.exist");
					showAddress(address.path);
					mustNotSee(
						"refused",
						() => {
							cy.get('[data-testid="sellos-no-access"]').should("be.visible");
							cy.get(`[data-testid="sellos-${address.marker}"]`).should("not.exist");
						},
						"@no-access"
					);
				}
			}
			say("done");
		}
		end();
	});
});
