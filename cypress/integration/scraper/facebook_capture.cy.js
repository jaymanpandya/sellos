// SOS-P6-10: the Facebook capture assist against the real server. The post comes from
// sellos.tests.ui_fixtures.facebook_post_sample (made up text and a number from sellos.tests.phones) and is
// removed afterwards. Nothing is read from Facebook.
context("SOS-P6-10: Facebook capture", () => {
	let post;

	beforeEach(() => {
		cy.bench("sellos.tests.ui_fixtures.facebook_post_sample").then((data) => {
			post = data;
		});
	});

	afterEach(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_facebook_captures");
	});

	it("an agent shares a post and saves it to the review queue in one press", () => {
		cy.signInFresh("agent");
		cy.intercept("POST", "**/api/method/sellos.scraper.api.save_facebook_post*").as("save");
		const query = new URLSearchParams({ url: post.url, text: post.text });
		cy.visit(`/sellos/inventory/facebook-capture?${query.toString()}`);
		cy.getByTestId("facebook-url").should("have.value", post.url);
		cy.getByTestId("facebook-save").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.getByTestId("facebook-notice").should("contain", "Saved to the review queue.");
		cy.getByTestId("facebook-saved").should("contain", "*".repeat(9) + post.phone_last3);
		cy.getByTestId("facebook-saved").should("not.contain", post.phone_digits);
		cy.getByTestId("facebook-queue").click();
		cy.getByTestId("candidate-row").contains(post.building).should("be.visible");
	});

	it("an agent pastes a link and text, sees the poster masked, and rejecting removes the poster", () => {
		cy.signInFresh("agent");
		cy.intercept("POST", "**/api/method/sellos.scraper.api.save_facebook_post*").as("save");
		cy.intercept("POST", "**/api/method/sellos.scraper.api.reject_listing_candidate*").as(
			"reject"
		);
		cy.visit("/sellos/inventory/portal-listings");
		cy.getByTestId("portal-facebook").click();
		cy.getByTestId("facebook-url").type(post.url, { delay: 0 });
		cy.getByTestId("facebook-text").filter("textarea").type(post.text, { delay: 0 });
		cy.getByTestId("facebook-save").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.getByTestId("facebook-queue").click();
		cy.getByTestId("candidate-row").contains(post.building).click();
		cy.getByTestId("candidate-poster-name").should("contain", "Gate Poster");
		cy.getByTestId("candidate-poster-phone")
			.should("contain", "*".repeat(9) + post.phone_last3)
			.and("not.contain", post.phone_digits);
		cy.getByTestId("candidate-reject").click();
		cy.wait("@reject").its("response.statusCode").should("eq", 200);
		cy.getByTestId("tab-Rejected").click();
		cy.getByTestId("candidate-row").contains(post.building).click();
		cy.getByTestId("candidate-poster").should("not.exist");
	});

	it("a post with no property in it is refused and nothing is saved", () => {
		cy.signInFresh("agent");
		cy.expectApiStatus("sellos.scraper.api.save_facebook_post", 417);
		cy.visit(
			`/sellos/inventory/facebook-capture?${new URLSearchParams({
				url: post.url,
				text: "Good morning everyone, have a nice day.",
			}).toString()}`
		);
		cy.getByTestId("facebook-save").click();
		cy.getByTestId("facebook-error").should("contain", "No property was found");
	});
});
