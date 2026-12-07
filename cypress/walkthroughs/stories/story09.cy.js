// Story 9: a partner from invite to protected lead. Company Admin, Channel Partner and Agent, on the
// Skyline Realty demo company. The Company Admin and the Partner take turns because the work passes
// between them: invite, details, approval, share, registration, protection. Every caption is in
// story09.json. The firm, the contact person, the buyer and every number are made for this run.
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
import { person, firmName, projectName, emailOf, runSeed } from "../support/people";
import story from "./story09.json";

// A scan of the signed agreement. The app checks that the file really is an image or a PDF it can read,
// so this is a real one pixel PNG.
const AGREEMENT = {
	contents: Cypress.Buffer.from(
		"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
		"base64"
	),
	fileName: "signed_agreement.png",
	mimeType: "image/png",
};

let invited = null;

describe("Story 9: a partner from invite to protected lead", () => {
	// The invited partner takes a seat on the demo company's plan (25 users). Give it back when the story
	// ends, whether it passed or failed, so the next run can invite again.
	after(() => {
		if (invited) bench("walkthrough_fixtures.release_seat", { email: invited });
	});

	it("walks the whole story", () => {
		const partner = person(3);
		const buyer = person(11);
		const firm = firmName();
		const email = emailOf(partner.first, partner.last, partner.seed, "example.com");
		invited = email;
		begin(story, { partner: partner.full, buyer: buyer.full, firm, project: "" });
		let firmPhone;
		let buyerPhone;
		let takenPhone;
		let project;
		let firmCode;

		bench("walkthrough_fixtures.phone", { seed: partner.seed + 500 }).then(
			(found) => (firmPhone = found.phone)
		);
		bench("walkthrough_fixtures.phone", { seed: buyer.seed + 900 }).then(
			(found) => (buyerPhone = found.phone)
		);
		bench("walkthrough_fixtures.company_buyer_phone").then(
			(found) => (takenPhone = found.phone)
		);

		// --- Act 1: the Company Admin invites the firm ------------------------------------------------
		act("company_admin");
		goTo("partners");
		cy.get('[data-testid="sellos-partners-page"]').should("be.visible");
		say("a_partners", "@partners-page");
		say("a_fill", "@partners-firm");
		slowType("@partners-firm", "{firm}");
		slowType("@partners-contact", "{partner}");
		slowType("@partners-email", email);
		say("a_invite", "@partners-invite");
		click("@partners-invite");
		cy.get('[data-testid="sellos-partners-notice"]').should("be.visible");
		cy.get(`[data-testid="sellos-partners-row"]:contains("${firm}")`)
			.should("have.attr", "data-status", "Invited")
			.within(() => {
				cy.get('[data-testid="sellos-partners-code"]').should("not.be.empty");
				cy.get('[data-testid="sellos-partners-approve"]').should("not.exist");
			});
		say("a_invited", `[data-testid="sellos-partners-row"]:contains("${firm}")`);
		bench("walkthrough_fixtures.set_password", { email, password: "Demo@2026" });
		say("a_mail", "@partners-notice");

		// --- Act 2: the Partner completes the firm's details -----------------------------------------
		act("channel_partner", undefined, { email: () => email });
		say("p_try", Cypress.env("WALK_VIEWPORT") === "phone" ? undefined : "@nav-leads");
		goTo("leads");
		cy.location("pathname").should("eq", "/sellos/partner/firm");
		cy.get('[data-testid="sellos-partner-firm-status"]').should("contain.text", "Invited");
		cy.get('[data-testid="sellos-partner-firm-message"]')
			.invoke("text")
			.should("match", /approve/i);
		cy.get('[data-testid="sellos-partner-firm-page"]').should(
			"contain.text",
			"approves your firm before you can register leads"
		);
		cy.get('[data-testid="sellos-partner-firm-page"]').should("contain.text", "Still needed");
		say("p_firm", "@partner-firm-state");
		mustNotSee(
			"p_must",
			() => {
				cy.get('[data-testid="sellos-lead-row"]').should("not.exist");
				cy.get('[data-testid="sellos-partner-shared-row"]').should("not.exist");
			},
			"@partner-firm-state"
		);
		say("p_fill", "@partner-firm-phone");
		cy.then(() => slowType("@partner-firm-phone", firmPhone));
		slowType("@partner-firm-rera", `A5210${String(partner.seed).padStart(7, "0")}`);
		slowType("@partner-firm-pan", `QXZPK${String(partner.seed % 10000).padStart(4, "0")}M`);
		say("p_file", "@partner-firm-agreement");
		cy.get('[data-testid="sellos-partner-firm-agreement"]').selectFile(AGREEMENT);
		say("p_save", "@partner-firm-save");
		click("@partner-firm-save");
		cy.get('[data-testid="sellos-partner-firm-status"]').should(
			"contain.text",
			"Pending approval"
		);
		say("p_pending", "@partner-firm-state");

		// --- Act 3: the Company Admin approves the firm and shares a project --------------------------
		act("company_admin");
		goTo("partners");
		cy.get(`[data-testid="sellos-partners-row"]:contains("${firm}")`).should(
			"have.attr",
			"data-status",
			"Pending approval"
		);
		cy.get(
			`[data-testid="sellos-partners-row"]:contains("${firm}") [data-testid="sellos-partners-code"]`
		)
			.invoke("text")
			.then((code) => (firmCode = code.trim()));
		say("a_pending", `[data-testid="sellos-partners-row"]:contains("${firm}")`);
		say(
			"a_approve",
			`[data-testid="sellos-partners-row"]:contains("${firm}") [data-testid="sellos-partners-approve"]`
		);
		click(
			`[data-testid="sellos-partners-row"]:contains("${firm}") [data-testid="sellos-partners-approve"]`
		);
		cy.get(`[data-testid="sellos-partners-row"]:contains("${firm}")`).should(
			"have.attr",
			"data-status",
			"Approved"
		);
		say("a_approved", `[data-testid="sellos-partners-row"]:contains("${firm}")`);
		goTo("shares");
		cy.get('[data-testid="sellos-shares-page"]').should("be.visible");
		say("a_shares", "@shares-page");
		// The projects load a moment after the page does: wait until the box knows them.
		cy.get('[data-testid="sellos-shares-project"]')
			.should(($box) => {
				expect(
					Object.keys(JSON.parse($box.attr("data-option-values") || "{}")).length
				).to.be.greaterThan(0);
			})
			.then(($box) => {
				const names = Object.values(JSON.parse($box.attr("data-option-values")));
				project = names.find((name) => /Regression Heights/.test(name)) || names[0];
				setVars({ project });
			});
		say("a_share_pick", "@shares-project");
		cy.then(() => choose("@shares-project", project));
		cy.then(() => click(`@shares-firm-${firmCode}`));
		say("a_share", "@shares-submit");
		click("@shares-submit");
		cy.get(`[data-testid="sellos-shares-row"]:contains("${firm}")`).should(
			"contain.text",
			"Active"
		);
		say("a_shared", `[data-testid="sellos-shares-row"]:contains("${firm}")`);

		// --- Act 4: the Partner sees the share and registers a buyer ---------------------------------
		act("channel_partner", undefined, { email: () => email });
		goTo("shared");
		cy.get('[data-testid="sellos-partner-shared-page"]').should("be.visible");
		cy.then(() =>
			cy.get('[data-testid="sellos-partner-shared-list"]').should("contain.text", project)
		);
		cy.get('[data-testid="sellos-partner-shared-list"]')
			.should("not.contain.text", "Regression Grid")
			.and("not.contain.text", "Regression Pricing");
		say("p_shared", "@partner-shared-list");
		goTo("register");
		cy.get('[data-testid="sellos-partner-register-page"]').should("be.visible");
		cy.get('[data-testid="sellos-partner-register-wording"]').should("not.be.empty");
		say("p_register", "@partner-register-wording");
		slowType("@partner-register-name", "{buyer}");
		cy.then(() => slowType("@partner-register-phone", buyerPhone));
		say("p_agreed", "@partner-register-agreed");
		click("@partner-register-agreed");
		click("@partner-register-submit");
		cy.get('[data-testid="sellos-partner-register-notice"]').should("be.visible");
		cy.get(`[data-testid="sellos-partner-register-row"]:contains("${buyer.full}")`).should(
			"contain.text",
			"Registered"
		);
		cy.get(`[data-testid="sellos-partner-register-row"]:contains("${buyer.full}")`)
			.invoke("text")
			.should("match", /\*/);
		say(
			"p_registered",
			`[data-testid="sellos-partner-register-row"]:contains("${buyer.full}")`
		);
		say("p_dup", "@partner-register-form");
		cy.then(() => slowType("@partner-register-name", "Another Buyer"));
		cy.then(() => slowType("@partner-register-phone", takenPhone));
		click("@partner-register-agreed");
		click("@partner-register-submit");
		cy.get('[data-testid="sellos-partner-register-error"]').should(
			"contain.text",
			"Not accepted: this buyer is already registered with the company."
		);
		say("p_dup_result", "@partner-register-error");
		mustNotSee(
			"p_dup_must",
			() =>
				cy
					.get('[data-testid="sellos-partner-register-error"]')
					.invoke("text")
					.should("have.length.below", 90),
			"@partner-register-error"
		);

		// --- Act 5: the Company Admin approves the registration and hands the lead to an agent -------
		act("company_admin");
		goTo("registrations");
		cy.get('[data-testid="sellos-registrations-page"]').should("be.visible");
		cy.get(`[data-testid="sellos-registrations-row"]:contains("${buyer.full}")`).should(
			"contain.text",
			"Registered"
		);
		say("a_regs", `[data-testid="sellos-registrations-row"]:contains("${buyer.full}")`);
		say(
			"a_reg_approve",
			`[data-testid="sellos-registrations-row"]:contains("${buyer.full}") [data-testid="sellos-registrations-approve"]`
		);
		click(
			`[data-testid="sellos-registrations-row"]:contains("${buyer.full}") [data-testid="sellos-registrations-approve"]`
		);
		cy.get(`[data-testid="sellos-registrations-row"]:contains("${buyer.full}")`).should(
			"contain.text",
			"Protected until"
		);
		say(
			"a_reg_approved",
			`[data-testid="sellos-registrations-row"]:contains("${buyer.full}")`
		);
		goTo("leads");
		slowType("@leads-search", "{buyer}");
		click("@leads-filter-apply");
		cy.get('[data-testid="sellos-lead-row"]').should("have.length", 1);
		click("@lead-select");
		choose("@bulk-agent", "Asha Agent");
		say("a_assign", "@bulk-reassign");
		click("@bulk-reassign");
		cy.get('[data-testid="sellos-bulk-result"]').should("contain.text", "reassigned");

		// --- Act 6: the Partner sees the protection and the results ----------------------------------
		act("channel_partner", undefined, { email: () => email });
		goTo("register");
		cy.get(`[data-testid="sellos-partner-register-row"]:contains("${buyer.full}")`).should(
			"contain.text",
			"Protected"
		);
		say(
			"p_protected",
			`[data-testid="sellos-partner-register-row"]:contains("${buyer.full}")`
		);
		goTo("results");
		cy.get('[data-testid="sellos-partner-reports-page"]').should("be.visible");
		cy.get('[data-testid="sellos-partner-reports-about"]').should(
			"contain.text",
			"Your own records only"
		);
		say("p_results", "@partner-reports-about");
		cy.get('[data-testid="sellos-partner-reports-page"]').should(
			"contain.text",
			"Not live yet"
		);
		say("p_not_live", "@partner-reports-page");
		mustNotSee(
			"p_must_regs",
			() => {
				cy.get(navItem("registrations")).should("not.exist");
			},
			"@nav"
		);

		// --- Act 7: the Agent works the lead, and cannot reach the partner screens -------------------
		act("agent");
		goTo("leads");
		slowType("@leads-search", "{buyer}");
		click("@leads-filter-apply");
		cy.get(`[data-testid="sellos-lead-row"]:contains("${buyer.full}")`)
			.should("have.length", 1)
			.and("contain.text", "Channel partner");
		say("g_leads", `[data-testid="sellos-lead-row"]:contains("${buyer.full}")`);
		click(`[data-testid="sellos-lead-row"]:contains("${buyer.full}") a`);
		cy.get('[data-testid="sellos-lead-phone"]').invoke("text").should("match", /\*/);
		say("g_masked", "@lead-phone");
		mustNotSee(
			"g_must_partners",
			() => {
				cy.get(navItem("partners")).should("not.exist");
				cy.visit("/sellos/company/partners");
				cy.get('[data-testid="sellos-no-access"]').should("be.visible");
				cy.get('[data-testid="sellos-partners-row"]').should("not.exist");
			},
			"@no-access"
		);
		mustNotSee(
			"g_must_results",
			() => {
				cy.visit("/sellos/partner/reports");
				cy.get('[data-testid="sellos-no-access"]').should("be.visible");
				cy.get('[data-testid="sellos-partner-reports-total"]').should("not.exist");
			},
			"@no-access"
		);
		end();
	});
});
