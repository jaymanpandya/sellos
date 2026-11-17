// SOS-P1-21: logging a call by hand on the lead screen, and the lists a Company Admin edits.
// The leads come from sellos.crm.api through seed_consent_leads. Each test makes its own leads, and
// the after hook puts the lists back to the standard ones.
context("SOS-P1-21: call outcomes and logging a call by hand", () => {
	let leads;

	beforeEach(() => {
		cy.bench("sellos.tests.ui_fixtures.reset_call_lists");
		cy.bench("sellos.tests.ui_fixtures.seed_consent_leads").then((made) => {
			leads = made;
		});
	});

	afterEach(() => {
		cy.bench("sellos.tests.ui_fixtures.remove_seeded_leads");
		cy.bench("sellos.tests.ui_fixtures.reset_call_lists");
	});

	const open = (role, status = "Consented") => {
		cy.signInFresh(role);
		cy.visit(`/sellos/crm/leads/${leads[status]}`);
		cy.getByTestId("lead-stage").should("have.attr", "data-stage", "New");
	};

	const logCall = () => {
		cy.intercept("POST", "**/api/method/sellos.crm.api.log_call*").as("logCall");
		cy.getByTestId("call-save").click();
	};

	const tomorrow = () => {
		const d = new Date(Date.now() + 24 * 3600 * 1000);
		const pad = (n) => String(n).padStart(2, "0");
		return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T10:30`;
	};

	it("offers the seven outcomes from the list", () => {
		open("agent");
		cy.getByTestId("call-outcome")
			.find("option")
			.should(($options) => {
				// The list loads after the lead, so the check retries until it is there.
				expect([...$options].map((o) => o.textContent.trim())).to.deep.eq([
					"Outcome",
					"Interested",
					"Call back later",
					"Not reachable",
					"Busy",
					"Wrong number",
					"Not interested",
					"Site visit booked",
				]);
			});
	});

	it("logs a call with its outcome, notes and duration on the timeline", () => {
		open("agent");
		cy.getByTestId("call-outcome").select("Interested");
		cy.getByTestId("call-duration").type("2");
		cy.getByTestId("call-notes").type("Wants a 3 BHK");
		cy.getByTestId("call-follow-up").should("not.exist");
		logCall();
		cy.wait("@logCall").its("response.statusCode").should("eq", 200);
		cy.getByTestId("lead-timeline-outcome")
			.first()
			.should("contain", "Interested")
			.and("contain", "2 min 0 s");
		cy.getByTestId("lead-timeline-item").first().should("contain", "Wants a 3 BHK");
		// The suggestion was only offered: the lead is still on New.
		cy.getByTestId("lead-stage").should("have.attr", "data-stage", "New");
	});

	it("offers the suggested stage and lets the agent take it or pick another", () => {
		open("agent");
		cy.getByTestId("call-outcome").select("Interested");
		cy.getByTestId("call-suggestion").should("contain", "Qualified").click();
		cy.getByTestId("call-stage").should("have.value", "Qualified");
		cy.getByTestId("call-stage").select("Negotiation");
		logCall();
		cy.wait("@logCall").its("response.statusCode").should("eq", 200);
		cy.getByTestId("lead-stage").should("have.attr", "data-stage", "Negotiation");
	});

	it("asks for the date and time of a follow up and creates it", () => {
		open("agent");
		cy.getByTestId("call-outcome").select("Call back later");
		cy.getByTestId("call-follow-up").should("be.visible");
		cy.getByTestId("call-follow-up").then(($input) => {
			// An empty date is stopped by the form itself, so no request is made.
			expect($input[0].validity.valueMissing).to.eq(true);
		});
		cy.getByTestId("call-follow-up").type(tomorrow());
		logCall();
		cy.wait("@logCall").its("response.statusCode").should("eq", 200);
		cy.getByTestId("lead-timeline-follow-up").should("have.length", 1);
		cy.getByTestId("lead-timeline-outcome").should("contain", "Call back later");
	});

	it("logs a call on an Opted out lead, with its warning still showing", () => {
		open("agent", "Opted out");
		cy.getByTestId("lead-consent-warning").should("have.attr", "data-level", "red");
		cy.getByTestId("call-outcome").select("Busy");
		cy.getByTestId("call-follow-up").type(tomorrow());
		cy.getByTestId("call-stage").select("Contacted");
		logCall();
		cy.wait("@logCall").its("response.statusCode").should("eq", 200);
		cy.getByTestId("lead-stage").should("have.attr", "data-stage", "Contacted");
		cy.getByTestId("lead-consent-warning").should("be.visible");
	});

	it("asks for a lost reason when a call moves the lead to Closed lost", () => {
		open("agent");
		cy.getByTestId("call-outcome").select("Not interested");
		cy.getByTestId("call-suggestion").should("contain", "Closed lost").click();
		cy.getByTestId("call-lost-reason").should("be.visible").select("Budget too low");
		logCall();
		cy.wait("@logCall").its("response.statusCode").should("eq", 200);
		cy.getByTestId("lead-stage").should("have.attr", "data-stage", "Closed lost");
		cy.getByTestId("lead-lost-reason-shown").should("contain", "Budget too low");
	});

	it("asks for a lost reason when the stage box moves the lead to Closed lost", () => {
		open("agent");
		cy.getByTestId("lead-stage-select").select("Closed lost");
		cy.getByTestId("lead-stage").should("have.attr", "data-stage", "New");
		cy.getByTestId("lead-lost-form").should("be.visible");
		cy.intercept("POST", "**/api/method/sellos.crm.api.move_lead_stage*").as("move");
		cy.getByTestId("lead-lost-reason").select("Bought elsewhere");
		cy.getByTestId("lead-lost-confirm").click();
		cy.wait("@move").its("response.statusCode").should("eq", 200);
		cy.getByTestId("lead-stage").should("have.attr", "data-stage", "Closed lost");
		cy.getByTestId("lead-lost-reason-shown").should("contain", "Bought elsewhere");
	});

	it("shows an agent no list editor, and lets a Company Admin edit the lists", () => {
		open("agent");
		cy.getByTestId("call-lists").should("not.exist");
		open("company_admin");
		cy.getByTestId("call-lists").find("summary").click();
		cy.intercept("POST", "**/api/method/sellos.crm.api.save_call_outcome*").as("save");
		cy.getByTestId("call-list-new").type("Gate Left message");
		cy.getByTestId("call-list-add").click();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.getByTestId("call-outcome").find("option").should("contain", "Gate Left message");
		// Make Busy stop needing a follow up, and the call logs without a date.
		cy.getByTestId("call-list-outcome")
			.contains("Busy")
			.parents("[data-testid=sellos-call-list-outcome]")
			.find("[data-testid=sellos-call-list-follow-up]")
			.uncheck();
		cy.wait("@save").its("response.statusCode").should("eq", 200);
		cy.getByTestId("call-outcome").select("Busy");
		cy.getByTestId("call-follow-up").should("not.exist");
	});
});
