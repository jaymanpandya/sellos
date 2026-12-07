// Story 2: a buyer enquires and is called. Guest, Company Admin, Agent, Sales Manager, on the Skyline
// Realty demo company. Covers the flows listed under "covers" in story02.json. Every caption is in that
// file. The buyer, the phone number and the project are made for this run, so nothing of an earlier run
// is reused.
import {
	bench,
	begin,
	act,
	say,
	click,
	slowType,
	choose,
	mustNotSee,
	goTo,
	navItem,
	end,
	setVars,
} from "../support/walk";
import { person, projectName } from "../support/people";
import story from "./story02.json";

const tomorrowAt = (hour) => {
	const day = new Date(Date.now() + 24 * 3600 * 1000);
	const pad = (n) => String(n).padStart(2, "0");
	return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}T${pad(hour)}:00`;
};

describe("Story 2: a buyer enquires and is called", () => {
	it("walks the whole story", () => {
		const buyer = person();
		const project = projectName();
		begin(story, { buyer: buyer.full, project });
		let key;
		let phone;

		// Set up what the demo company lacks: Asha has no mobile number for click to call to ring first.
		bench("walkthrough_fixtures.give_agent_mobile", {
			agent: "agent1.skyline@demo.example.com",
		});

		// --- Act 1: the buyer, who is not signed in -------------------------------------------------
		bench("walkthrough_fixtures.enquiry_key").then((found) => {
			key = found.key;
		});
		bench("walkthrough_fixtures.phone", { seed: buyer.seed }).then((found) => {
			phone = found.phone;
		});
		act("guest");
		cy.then(() => cy.visit(`/enquiry?k=${key}`));
		cy.get('[data-testid="sellos-enquiry-form"]').should("be.visible");
		say("g_open", "@enquiry-page");
		say("g_wording", "@enquiry-wording");
		cy.get('[data-testid="sellos-enquiry-wording"]').should("not.be.empty");
		say("g_fill", "@enquiry-name");
		slowType("@enquiry-name", "{buyer}");
		cy.then(() => slowType("@enquiry-phone", phone));
		say("g_send", "@enquiry-submit");
		click("@enquiry-submit");
		cy.get('[data-testid="sellos-enquiry-result"]')
			.should("contain.text", "Thank you")
			.invoke("text")
			.should("match", /reference/i);
		say("g_thanks", "@enquiry-result");
		mustNotSee(
			"g_not_known",
			() =>
				cy
					.get('[data-testid="sellos-enquiry-result"]')
					.invoke("text")
					.should("not.match", /already|existing|known|duplicate|merged/i),
			"@enquiry-result"
		);
		// A wrong key is refused with one plain line.
		cy.visit("/enquiry?k=notakey0000");
		cy.get('[data-testid="sellos-enquiry-form"]').should("be.visible");
		say("g_badkey", "@enquiry-form");
		slowType("@enquiry-name", "{buyer}");
		cy.then(() => slowType("@enquiry-phone", phone));
		click("@enquiry-submit");
		cy.get('[data-testid="sellos-enquiry-result"]').should(
			"contain.text",
			"We could not take this form. Please check it and try again."
		);

		// --- Act 2: the Company Admin ---------------------------------------------------------------
		act("company_admin");
		goTo("leads");
		cy.get('[data-testid="sellos-leads-page"]').should("be.visible");
		say("a_leads", "@leads-page");
		say("a_search", "@leads-search");
		slowType("@leads-search", "{buyer}");
		click("@leads-filter-apply");
		cy.get('[data-testid="sellos-lead-row"]')
			.should("have.length", 1)
			.and("contain.text", buyer.full);
		cy.get('[data-testid="sellos-lead-row-stage"]').should("contain.text", "New");
		say("a_row", `[data-testid="sellos-lead-row"]:contains("${buyer.full}")`);
		click(`[data-testid="sellos-lead-row"]:contains("${buyer.full}") a`);
		cy.get('[data-testid="sellos-lead-page"]').should("be.visible");
		cy.get('[data-testid="sellos-lead-consent-status"]').should("contain.text", "Consented");
		cy.get('[data-testid="sellos-lead-consent-records"]')
			.should("contain.text", "Inquiry")
			.and("contain.text", "expires");
		cy.get('[data-testid="sellos-lead-consent-warning"]').should("not.exist");
		say("a_consent", "@lead-consent-status");
		cy.get('[data-testid="sellos-lead-timeline"]').should("contain.text", "enquiry page");
		cy.get('[data-testid="sellos-lead-stage"]').should("have.attr", "data-stage", "New");
		say("a_timeline", "@lead-timeline");
		goTo("leads");
		slowType("@leads-search", "{buyer}");
		click("@leads-filter-apply");
		cy.get('[data-testid="sellos-lead-row"]').should("have.length", 1);
		say("a_pick", "@lead-select");
		click("@lead-select");
		cy.get('[data-testid="sellos-bulk-count"]').should("contain.text", "1 selected");
		say("a_agent", "@bulk-agent");
		choose("@bulk-agent", "Asha Agent");
		say("a_reassign", "@bulk-reassign");
		click("@bulk-reassign");
		cy.get('[data-testid="sellos-bulk-result"]').should("contain.text", "reassigned");
		say("a_done", "@bulk-result");
		click(`[data-testid="sellos-lead-row"]:contains("${buyer.full}") a`);
		cy.get('[data-testid="sellos-lead-page"]').should("be.visible");
		cy.get('[data-testid="sellos-assignment-log"]')
			.should("contain.text", "Bulk")
			.and("contain.text", "Asha Agent");
		say("a_log", "@assignment-log");

		// --- Act 3: the Agent -----------------------------------------------------------------------
		act("agent");
		cy.get('[data-testid="sellos-today"]').should("be.visible");
		cy.get('[data-testid="sellos-today-section-new_leads"]').should(
			"contain.text",
			buyer.full
		);
		say("b_today", "@today-section-new_leads");
		cy.get(
			`[data-testid="sellos-today-row"]:contains("${buyer.full}") [data-testid="sellos-today-call"]`
		)
			.first()
			.should("be.visible");
		click(
			`[data-testid="sellos-today-row"]:contains("${buyer.full}") [data-testid="sellos-today-call"]`
		);
		cy.get('[data-testid="sellos-today-number"]').should("contain.text", "*");
		say("b_masked", "@today-number");
		cy.get('[data-testid="sellos-notification-bell"]').should("be.visible");
		click("@notification-bell");
		cy.get('[data-testid="sellos-notification-item"]')
			.filter(`:contains("${buyer.full}")`)
			.should("have.length.at.least", 1);
		say("b_bell", `[data-testid="sellos-notification-item"]:contains("${buyer.full}")`);
		click(`[data-testid="sellos-notification-item"]:contains("${buyer.full}")`);
		cy.get('[data-testid="sellos-lead-page"]').should("be.visible");
		cy.get('[data-testid="sellos-lead-name"]').should("contain.text", buyer.full);
		say("b_lead", "@click-to-call");
		click("@click-to-call");
		cy.get('[data-testid="sellos-call-dialog"]').should("be.visible");
		cy.get('[data-testid="sellos-call-consent"]').should("have.attr", "data-level", "none");
		cy.get('[data-testid="sellos-call-warning"]').should("not.exist");
		say("b_dialog", "@call-consent-box");
		say("b_start", "@call-start");
		click("@call-start");
		cy.get('[data-testid="sellos-call-stage"]').should(
			"have.attr",
			"data-stage",
			"agent_ringing"
		);
		bench("walkthrough_fixtures.play_call", {
			agent: "agent1.skyline@demo.example.com",
			step: "agent_answers",
		});
		cy.get('[data-testid="sellos-call-stage"]').should(
			"have.attr",
			"data-stage",
			"connecting"
		);
		bench("walkthrough_fixtures.play_call", {
			agent: "agent1.skyline@demo.example.com",
			step: "lead_answers",
		});
		cy.get('[data-testid="sellos-call-stage"]').should("have.attr", "data-stage", "connected");
		say("b_answer", "@call-stage");
		bench("walkthrough_fixtures.play_call", {
			agent: "agent1.skyline@demo.example.com",
			step: "hangup",
		});
		cy.get('[data-testid="sellos-call-outcome-form"]').should("be.visible");
		say("b_hangup", "@call-outcome-form");
		say("b_outcome", "@call-outcome");
		choose("@call-outcome", "Call back later");
		slowType("@call-notes", "Wants a 3 BHK, will ring after lunch");
		cy.get('[data-testid="sellos-call-follow-up"]').should("be.visible");
		say("b_follow", "@call-follow-up");
		cy.get('[data-testid="sellos-call-follow-up"]').type(tomorrowAt(11));
		click("@call-outcome-save");
		cy.get('[data-testid="sellos-call-dialog"]').should("not.exist");
		cy.get('[data-testid="sellos-lead-timeline-outcome"]').should(
			"contain.text",
			"Call back later"
		);
		say("b_saved", "@lead-timeline");
		slowType("@lead-visit-project", "{project}");
		cy.get('[data-testid="sellos-lead-visit-when"]').type(tomorrowAt(15));
		say("b_visit", "@lead-visit-save");
		click("@lead-visit-save");
		cy.get('[data-testid="sellos-lead-stage"]').should(
			"have.attr",
			"data-stage",
			"Site visit booked"
		);
		cy.get('[data-testid="sellos-lead-visit-confirmation"]').should(
			"contain.text",
			"Not confirmed"
		);
		say("b_visit_done", "@lead-visit-confirmation");

		// --- Act 4: the Sales Manager ---------------------------------------------------------------
		act("sales_manager");
		cy.get('[data-testid="sellos-today-scope"]').should("be.visible");
		say("c_today", "@today-scope");
		cy.get('[data-testid="sellos-today-section-follow_ups"]')
			.invoke("text")
			.should("match", /Asha Agent \(\d+\)/)
			.and("match", /Bilal Agent \(\d+\)/);
		say("c_group", "@today-section-follow_ups");
		goTo("visits");
		cy.get('[data-testid="sellos-visits-page"]').should("be.visible");
		cy.get('[data-testid="sellos-visits-tomorrow"]').should("contain.text", project);
		say("c_visits", "@visits-tomorrow");
		mustNotSee(
			"c_must",
			() => {
				for (const item of ["users", "telephony", "partners"]) {
					cy.get(navItem(item)).should("not.exist");
				}
			},
			"@nav"
		);
		end();
	});
});
