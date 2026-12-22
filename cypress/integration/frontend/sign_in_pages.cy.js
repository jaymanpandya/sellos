// SOS-UI-LOGIN: every page a person sees before they sign in has the look of the SellOS sign in screen: forgot password,
// the page a reset link opens, an expired link, the invitation link and the two step code page. Mail is captured in the
// Email Queue (sellos/tests/sign_in_fixtures.py) and never sent. Fixtures are put back after the spec.
context("SOS-UI-LOGIN: sign in pages", () => {
	const NEW_PASSWORD = "Sellos-Reset-7391-Quartz";
	const EXPIRED_PASSWORD = "Sellos-Expired-4408-Quartz"; // never saved, so a failed change can be told from an old one
	// Each fixture call is a bench command, so the spec makes as few as it can. The Agent is put back once, in after().
	const fixture = (name, kwargs) => cy.bench("sellos.tests.sign_in_fixtures." + name, kwargs);

	// What the sign in screen looks like: the neutral page, a white 14px card, the green button, 44px fields, no sideways scroll.
	const expectSellosLook = ({ button = true } = {}) => {
		cy.getByTestId("sign-in-brand").should("be.visible");
		cy.get("body").should("have.css", "background-color", "rgb(244, 245, 247)");
		cy.get("body").should("have.css", "font-family").and("contain", "Inter");
		cy.get(".page-card:visible, .error-page > div:visible")
			.first()
			.should("have.css", "border-top-left-radius", "14px")
			.and("have.css", "background-color", "rgb(255, 255, 255)");
		if (button) {
			cy.get(".es-button[data-variant='solid']:visible, .btn-primary:visible")
				.first()
				.should("have.css", "background-color", "rgb(15, 76, 53)")
				.and("have.css", "border-top-left-radius", "10px");
		}
		cy.get("body").then(($body) => {
			// The message page has no fields.
			$body
				.find(".form-control:visible:not(:focus)")
				.each((_, field) =>
					expect(getComputedStyle(field).borderTopColor).to.eq("rgb(119, 131, 153)")
				);
			$body
				.find(".form-control:visible")
				.each((_, field) => expect(field.offsetHeight).to.be.at.least(44));
		});
		cy.document().then((doc) => {
			expect(doc.documentElement.scrollWidth).to.be.at.most(doc.documentElement.clientWidth);
		});
	};

	// The page saves the password, then signs the person in and leaves the page. A refusal leaves it with a red line.
	const leavesThePage = () => cy.location("pathname").should("not.contain", "update-password");

	const choosePassword = (password) => {
		cy.get("#new_password").type(password, { log: false });
		cy.get("#confirm_password").type(password, { log: false });
		cy.get("#update").should("not.be.disabled").click();
	};

	let agent;
	before(() => {
		fixture("prepare").then((who) => {
			agent = who;
		});
	});
	after(() => {
		fixture("restore");
	});
	beforeEach(() => {
		cy.clearAllCookies();
		cy.viewport(1280, 900);
	});

	it("request a reset link: forgot password looks like the sign in screen and the mail is captured", () => {
		cy.visit("/login#forgot");
		cy.contains("h4", "Forgot your password?").should("be.visible");
		expectSellosLook();
		cy.get("#forgot_email").type(agent.user);
		cy.get(".btn-forgot").should("not.be.disabled").click();
		cy.get("section.for-forgot .login-success-banner")
			.should("not.have.class", "hidden")
			.and("contain", "The link is on its way.");
		fixture("latest_mail").then(({ status, link }) => {
			expect(status).to.eq("Not Sent");
			expect(link).to.match(/^\/update-password\?key=/);
		});
	});

	it("forgot password at 390px has no sideways scroll", () => {
		cy.viewport(390, 844);
		cy.visit("/login#forgot");
		cy.contains("h4", "Forgot your password?").should("be.visible");
		expectSellosLook();
	});

	it("open a reset link and set a password", () => {
		fixture("make_link", { kind: "reset" }).then(({ link }) => {
			cy.visit(link);
			cy.contains("h4", "Set Password").should("be.visible");
			expectSellosLook();
			choosePassword(NEW_PASSWORD);
			leavesThePage();
		});
		fixture("password_works", { password: NEW_PASSWORD }).its("works").should("eq", true);
	});

	it("an expired link says so in plain words and changes nothing", () => {
		fixture("make_link", { kind: "expired" }).then(({ link }) => {
			cy.visit(link);
			cy.contains("h4", "Set Password").should("be.visible");
			choosePassword(EXPIRED_PASSWORD);
			cy.get(".login-error-banner")
				.should("be.visible")
				.and("contain", "This link has expired. Ask for a new one.");
			expectSellosLook();
		});
		fixture("password_works", { password: EXPIRED_PASSWORD }).its("works").should("eq", false);
	});

	it("a link that was already used is refused in plain words", () => {
		fixture("make_link", { kind: "reset" }).then(({ link }) => {
			cy.visit(link);
			choosePassword(NEW_PASSWORD);
			leavesThePage();
			cy.clearAllCookies();
			cy.visit(link);
			choosePassword("Sellos-Second-5521-Quartz");
			cy.get(".login-error-banner")
				.should("be.visible")
				.and("contain", "This link was already used or is not valid. Ask for a new one.");
		});
	});

	it("the invitation link welcomes the person and asks for a password", () => {
		fixture("make_link", { kind: "invitation" }).then(({ link }) => {
			expect(link).to.contain("welcome=1");
			cy.visit(link);
			cy.contains("h4", "Welcome").should("be.visible");
			cy.contains(
				".page-card-subtitle",
				"Choose a password to finish setting up your account."
			).should("be.visible");
			expectSellosLook();
			choosePassword(NEW_PASSWORD);
			leavesThePage();
		});
		fixture("password_works", { password: NEW_PASSWORD }).its("works").should("eq", true);
	});

	it("the invitation link at 390px has no sideways scroll", () => {
		cy.viewport(390, 844);
		fixture("make_link", { kind: "invitation" }).then(({ link }) => {
			cy.visit(link);
			cy.contains("h4", "Welcome").should("be.visible");
			expectSellosLook();
		});
	});

	// The message page is what Frappe shows for a sign in link that has expired (login_via_key answers 403 with it). That
	// method is rate limited per hour, so the spec opens the page itself, which is the same template.
	it("the message page of an expired sign in link has the same look", () => {
		cy.visit({
			url: "/message",
			qs: {
				title: "This link does not work",
				message: "This sign in link has expired or is not valid. Ask for a new one.",
			},
		});
		cy.contains("This sign in link has expired or is not valid. Ask for a new one.").should(
			"be.visible"
		);
		expectSellosLook({ button: false });
	});

	it("the two step code page has the same look", () => {
		cy.intercept("POST", "**/api/method/login", {
			statusCode: 200,
			body: {
				message: "No Token",
				verification: { method: "OTP App", setup: true, qrcode: "" },
				tmp_id: "spec",
			},
		}).as("login");
		cy.visit("/login");
		cy.get("#login_email").type("someone@example.com");
		cy.get("#login_password").type("not-used", { log: false });
		cy.get(".es-button[type=submit]").first().click();
		cy.wait("@login");
		cy.get("#login_token").should("be.visible");
		expectSellosLook();
		cy.get("#verify_token").should("have.css", "background-color", "rgb(15, 76, 53)");
	});
});
