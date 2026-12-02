// SOS-P3-10: the market assistant, against the real server. The site answers with the planned fake model (the
// Assistant model "fake", which only a site that allows tests honours), so no real model is called. The known
// building and its three registered sales come from sellos.tests.ui_fixtures.seed_market_profile and are removed
// afterwards, with the questions the spec logged.
context("SOS-P3-10: the market assistant", () => {
	let previous = "";

	beforeEach(() => {
		cy.bench("sellos.tests.ui_fixtures.set_assistant_model", { value: "fake" }).then(
			(made) => {
				previous = made.previous;
			}
		);
	});

	afterEach(() => {
		cy.bench("sellos.tests.ui_fixtures.set_assistant_model", { value: previous });
		cy.bench("sellos.tests.ui_fixtures.remove_assistant_questions");
		cy.bench("sellos.tests.ui_fixtures.remove_gate_market");
	});

	const ask = (text) => {
		cy.get('textarea[data-testid="sellos-assistant-question"]').clear().type(text);
		cy.getByTestId("assistant-ask").click();
	};

	it("an answer lists the records behind it and each building opens its profile", () => {
		cy.bench("sellos.tests.ui_fixtures.seed_market_profile").then((made) => {
			cy.signInFresh("agent");
			cy.visit("/sellos/inventory/assistant");
			ask(`What are the recent sales in ${made.name}?`);
			cy.getByTestId("assistant-answer").should("contain", "3 registered sales");
			cy.getByTestId("assistant-refusal").should("not.exist");
			// The building and its three sales.
			cy.getByTestId("assistant-record").should("have.length", 4);
			cy.getByTestId("assistant-records").should("contain", "Transaction Rate");
			cy.getByTestId("assistant-record").contains(made.name).click();
			cy.getByTestId("market-page").should("be.visible");
		});
	});

	it("an unknown building is refused and no figure is invented", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos/inventory/assistant");
		ask("What is the price in Gate Nowhere Heights?");
		cy.getByTestId("assistant-refusal")
			.should("contain", "No building called Gate Nowhere Heights")
			.and("not.contain", "99");
		cy.getByTestId("assistant-answer").should("not.exist");
		cy.getByTestId("assistant-record").should("not.exist");
	});

	it("a blank question is asked for, not sent", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos/inventory/assistant");
		cy.getByTestId("assistant-ask").click();
		cy.getByTestId("assistant-error").should("contain", "Type a question");
		cy.getByTestId("assistant-answer").should("not.exist");
	});

	it("the Buildings screen opens the assistant", () => {
		cy.signInFresh("agent");
		cy.visit("/sellos/inventory/buildings");
		cy.getByTestId("buildings-assistant").click();
		cy.getByTestId("assistant-page").should("be.visible");
	});
});
