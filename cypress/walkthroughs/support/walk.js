// The walkthrough helpers (see cypress/walkthroughs/README.md).
//
//   begin(story, vars)      load a story's data file (captions, acts, covers) and start the clock
//   act(role, name?)        title card "Act 2 of 5: Asha, Agent", then sign that person in
//   say(key, target?)       caption bar at the bottom, a gold ring on the target, held long enough to read
//   click(target)           ring, cursor dot, click, then a pause
//   slowType(target, text)  type one key at a time (90 ms a key), cursor dot in the box
//   mustNotSee(key, check)  red "Must not see" caption, then the check that proves it is not there
//   bench(method, kwargs)   a server side helper on the demo site (never any other site)
//   end()                   check every caption was used, write the transcript
//
// Captions are never written in a spec. A spec names a key and the text comes from the story's
// captions file, which Jayman edits. A caption has no hyphen in it. Every beat also asserts the screen:
// the target of say() and click() must be on screen, and a story adds its own should() after each action.
import { demoSite } from "./guard";

const PASSWORD = "Demo@2026";
const TEAL = "#0e7c7b";
const GOLD = "#e4b33c";
const RED = "#c0392b";

// The pace, in milliseconds. A story's data file may override any of these under "pace".
const SLOW = {
	captionMinMs: 3000, // a caption stays at least this long
	captionPerCharMs: 60, // and 0.06 seconds for each character, whichever is longer
	afterClickMs: 1200, // after every click
	typeDelayMs: 90, // each key
	cursorTravelMs: 500, // the dot arrives before the click
	titleCardMs: 3000, // an act's title card
};
const FAST = {
	captionMinMs: 0,
	captionPerCharMs: 0,
	afterClickMs: 0,
	typeDelayMs: 0,
	cursorTravelMs: 0,
	titleCardMs: 0,
};

// The seeded demo users of each company, by role (docs/DEMO.md).
const COMPANY_WORD = { demoalpha: "skyline", demobeta: "greenfield" };
const ROLE_USER = {
	company_admin: (word) => `admin.${word}@demo.example.com`,
	agent: (word) => `agent1.${word}@demo.example.com`,
	agent_two: (word) => `agent2.${word}@demo.example.com`,
	sales_manager: (word) => `sales.${word}@demo.example.com`,
	channel_partner: (word) => `partner.${word}@demo.example.com`,
	client: (word) => `client.${word}@demo.example.com`,
	platform_admin: () => "platform@demo.example.com",
};
const ROLE_LABEL = {
	guest: "Guest",
	company_admin: "Company Admin",
	agent: "Agent",
	agent_two: "Agent",
	sales_manager: "Sales Manager",
	channel_partner: "Channel Partner",
	client: "Client",
	platform_admin: "Platform Admin",
};

let W = null;

const isFast = () => Cypress.env("WALK_SPEED") === "fast";
const pace = () => ({ ...(isFast() ? FAST : SLOW), ...(isFast() ? {} : (W && W.cfg.pace) || {}) });

// "@name" is the test id sellos-name. Anything else is a CSS selector.
export function selector(target) {
	if (typeof target !== "string") throw new Error("A walkthrough target is a string.");
	if (!target.startsWith("@")) return target;
	// On a phone the side navigation is the bottom bar: "@nav" and "@nav-leads" mean its items.
	const name =
		Cypress.env("WALK_VIEWPORT") === "phone"
			? target.slice(1).replace(/^nav\b/, "phone-nav")
			: target.slice(1);
	return `[data-testid="sellos-${name}"]`;
}

// The selector of a navigation item, for a check that it is, or is not, there.
export const navItem = (key) => selector(`@nav-${key}`);

function fill(text, vars) {
	return String(text).replace(/\{(\w+)\}/g, (_all, name) => {
		if (!(name in vars))
			throw new Error(`The caption has {${name}} but the story has no value for it.`);
		return String(vars[name]);
	});
}

function checkCaption(key, text) {
	if (/[-‐-―−]/.test(text)) {
		throw new Error(`Caption "${key}" has a hyphen or dash in it: ${text}`);
	}
	return text;
}

// --- the picture --------------------------------------------------------------------------------------

const STYLE = `
#wk-root, #wk-root * { box-sizing: border-box; }
#wk-caption { position: fixed; left: 50%; bottom: 20px; transform: translateX(-50%); width: min(880px, calc(100vw - 24px));
  background: #fff; color: #17323a; border-top: 5px solid ${TEAL}; border-radius: 10px; padding: 14px 20px 16px;
  box-shadow: 0 10px 34px rgba(0,0,0,.28); font: 600 20px/1.4 "DM Sans", system-ui, sans-serif; z-index: 2147483640;
  pointer-events: none; }
#wk-caption .wk-label { display: none; font-size: 12px; letter-spacing: .08em; text-transform: uppercase; margin-bottom: 4px; }
#wk-caption.wk-must { border-top-color: ${RED}; color: ${RED}; }
#wk-caption.wk-must .wk-label { display: block; font-weight: 800; }
#wk-step { position: fixed; top: 12px; right: 12px; background: ${TEAL}; color: #fff; border-radius: 999px; padding: 6px 14px;
  font: 700 14px/1 "DM Sans", system-ui, sans-serif; z-index: 2147483641; pointer-events: none; }
#wk-ring { position: fixed; border: 4px solid ${GOLD}; border-radius: 10px; box-shadow: 0 0 0 4px rgba(228,179,60,.35), 0 0 22px rgba(228,179,60,.8);
  z-index: 2147483639; pointer-events: none; transition: all .25s ease; }
#wk-address { position: fixed; top: 10px; left: 50%; transform: translateX(-50%); max-width: calc(100vw - 260px); white-space: nowrap; overflow: hidden; background: #fff; color: #17323a; border: 2px solid ${TEAL}; border-radius: 8px;
  padding: 6px 12px; font: 600 15px/1.2 ui-monospace, Menlo, monospace; z-index: 2147483641; pointer-events: none; }
#wk-address::before { content: "Address  "; color: ${TEAL}; font-family: "DM Sans", system-ui, sans-serif; font-weight: 800; }
#wk-dot { position: fixed; width: 22px; height: 22px; margin: -11px 0 0 -11px; border-radius: 50%; background: ${TEAL}; border: 3px solid #fff;
  box-shadow: 0 2px 8px rgba(0,0,0,.45); z-index: 2147483642; pointer-events: none; transition: left .5s ease, top .5s ease, transform .15s ease; }
#wk-dot.wk-press { transform: scale(1.7); }
#wk-card { position: fixed; inset: 0; display: flex; align-items: center; justify-content: center; background: rgba(8,38,40,.94);
  z-index: 2147483647; }
#wk-card .wk-box { background: #fff; border-top: 8px solid ${TEAL}; border-radius: 14px; padding: 36px 56px; text-align: center; max-width: 86vw;
  font-family: "Syne", "DM Sans", system-ui, sans-serif; }
#wk-card .wk-small { color: ${TEAL}; font: 700 18px/1 "DM Sans", system-ui, sans-serif; letter-spacing: .08em; text-transform: uppercase; }
#wk-card .wk-big { color: #17323a; font-size: 40px; font-weight: 800; margin-top: 14px; }
@media (max-width: 500px) { #wk-caption { font-size: 15px; padding: 10px 14px 12px; bottom: 10px; } #wk-card .wk-box { padding: 24px 22px; } #wk-card .wk-big { font-size: 28px; } }
`;

// Put the overlay into the page, again if a reload removed it.
function overlay(win) {
	const doc = win.document;
	if (!doc.getElementById("wk-style")) {
		const style = doc.createElement("style");
		style.id = "wk-style";
		style.textContent = STYLE;
		doc.head.appendChild(style);
	}
	let root = doc.getElementById("wk-root");
	if (!root) {
		root = doc.createElement("div");
		root.id = "wk-root";
		root.innerHTML =
			'<div id="wk-ring" style="display:none"></div><div id="wk-dot" style="display:none"></div>' +
			'<div id="wk-address" style="display:none"></div><div id="wk-step"></div><div id="wk-caption" style="display:none"><div class="wk-label">Must not see</div><div class="wk-text"></div></div>';
		doc.body.appendChild(root);
	}
	return root;
}

function paintStep(win, n) {
	const root = overlay(win);
	const total = W.stepTotal ? ` of ${W.stepTotal}` : "";
	root.querySelector("#wk-step").textContent = `Step ${n}${total}`;
}

function paintCaption(win, text, must, n) {
	const root = overlay(win);
	const bar = root.querySelector("#wk-caption");
	bar.className = must ? "wk-must" : "";
	bar.querySelector(".wk-text").textContent = text;
	bar.style.display = "block";
	paintStep(win, n);
}

function paintTarget(win, el, dotOnly) {
	const root = overlay(win);
	const ring = root.querySelector("#wk-ring");
	const dot = root.querySelector("#wk-dot");
	const rect = el.getBoundingClientRect();
	if (!dotOnly) {
		ring.style.display = "block";
		ring.style.left = `${rect.left - 6}px`;
		ring.style.top = `${rect.top - 6}px`;
		ring.style.width = `${rect.width + 12}px`;
		ring.style.height = `${rect.height + 12}px`;
	}
	dot.style.display = "block";
	dot.style.left = `${rect.left + Math.min(rect.width / 2, 120)}px`;
	dot.style.top = `${rect.top + rect.height / 2}px`;
}

function clearTarget(win) {
	const root = overlay(win);
	root.querySelector("#wk-ring").style.display = "none";
}

function wait(ms) {
	if (ms > 0) cy.wait(ms, { log: false });
}

const holdFor = (text) => {
	const p = pace();
	return Math.max(p.captionMinMs, Math.round(p.captionPerCharMs * text.length));
};

// Called while the film runs, so the time is when the caption was on screen, not when it was queued.
function record(kind, text, n) {
	W.lines.push({ n, act: W.actNo, who: W.actName, kind, text, atMs: Date.now() - W.t0 });
}

// Scroll to a target so the gold ring and the dot land on what is on screen, clear of the caption bar at
// the bottom, and assert it is there. A tall target starts at the top; any other sits in the middle.
function showTarget(target, dotOnly = false, mustBeVisible = true) {
	return cy
		.get(selector(target), { log: false })
		.first()
		.then(($el) => {
			const el = $el[0];
			const tall =
				el.getBoundingClientRect().height >
				el.ownerDocument.defaultView.innerHeight * 0.45;
			el.scrollIntoView({ block: tall ? "start" : "center", inline: "nearest" });
		})
		.should(mustBeVisible ? "be.visible" : "exist")
		.then(($el) => {
			cy.window({ log: false }).then((win) => paintTarget(win, $el[0], dotOnly));
		});
}

// --- the story ----------------------------------------------------------------------------------------

// Every caption is used once, except "signin", which is used once for each act after the first that signs
// someone in.
function defaultSteps(story) {
	const keys = Object.keys(story.captions).length;
	const signedIn = story.acts.filter((a) => a.role !== "guest").length;
	return story.captions.signin ? keys + Math.max(0, signedIn - 1) : keys;
}

export function begin(story, vars = {}, options = {}) {
	const site = demoSite();
	const id = site.replace(/^sellos_tenant_/, "").replace(/\.localhost$/, "");
	W = {
		cfg: story,
		vars: { ...vars },
		site,
		word: COMPANY_WORD[id] || id,
		step: 0,
		stepTotal: options.steps || defaultSteps(story),
		actNo: 0,
		actName: "",
		lines: [],
		used: new Set(),
		t0: Date.now(),
	};
	for (const [key, text] of Object.entries(story.captions)) checkCaption(key, text);
	return W;
}

function caption(key) {
	const raw = W.cfg.captions[key];
	if (raw === undefined) throw new Error(`The story has no caption called "${key}".`);
	W.used.add(key);
	return checkCaption(key, fill(raw, W.vars));
}

export function setVars(values) {
	Object.assign(W.vars, values);
}

// A caption runs in three parts: resolve the words (so a name made by the story is in them), put them on
// screen with the ring, hold them long enough to read. A permission check shows its red caption after the
// check has run, because the check may open another page and a page load takes the caption away.
function show(key, target, must, check) {
	return cy.then(() => {
		const text = caption(key);
		W.step += 1;
		const n = W.step;
		record(must ? "must-not-see" : "say", text, n);
		if (check) check();
		cy.window({ log: false }).then((win) => paintCaption(win, text, must, n));
		if (target) showTarget(target);
		wait(holdFor(text));
	});
}

export function say(key, target) {
	return show(key, target, false);
}

// A permission check: check() asserts the thing is not there, and the caption is red.
export function mustNotSee(key, check, target) {
	return show(key, target, true, check);
}

export function click(target, options) {
	showTarget(target, false, !(options && options.force));
	wait(pace().cursorTravelMs);
	cy.window({ log: false }).then((win) => {
		const dot = overlay(win).querySelector("#wk-dot");
		dot.classList.add("wk-press");
		win.setTimeout(() => dot.classList.remove("wk-press"), 250);
	});
	cy.get(selector(target), { log: false }).first().click(options);
	wait(pace().afterClickMs);
	return cy.window({ log: false }).then((win) => clearTarget(win));
}

export function slowType(target, text, options = {}) {
	return cy.then(() => {
		const value = fill(text, W.vars);
		showTarget(target);
		wait(pace().cursorTravelMs);
		cy.get(selector(target), { log: false }).first().click({ log: false });
		cy.get(selector(target), { log: false })
			.first()
			.clear({ log: false })
			.type(value, { delay: pace().typeDelayMs, log: false, ...options });
		cy.get(selector(target), { log: false }).first().should("have.value", value);
		cy.window({ log: false }).then((win) => clearTarget(win));
	});
}

// A person picks from a box. The app's boxes are a trigger that opens a list (a native select answers too).
export function choose(target, label) {
	const tidy = (text) => String(text).replace(/\s+/g, " ").trim();
	showTarget(target);
	wait(pace().cursorTravelMs);
	cy.get(selector(target), { log: false })
		.first()
		.then(($el) => {
			if ($el.is("select")) {
				cy.wrap($el, { log: false }).select(label);
				return;
			}
			cy.wrap($el, { log: false }).click();
			wait(pace().afterClickMs / 2);
			// A click can miss while the list is still settling (it opens with a short animation): if the
			// list is still open after the click, click again, up to three times.
			const pick = (attempt) => {
				cy.get('[role="option"]', { log: false })
					.filter((_, el) => {
						const text = tidy(el.innerText);
						return text === label || text.startsWith(`${label} `);
					})
					.first()
					.should("be.visible")
					.then(($option) => {
						$option[0].scrollIntoView({ block: "nearest" });
						cy.window({ log: false }).then((win) =>
							paintTarget(win, $option[0], true)
						);
						wait(pace().cursorTravelMs);
						cy.wrap($option, { log: false }).click({ scrollBehavior: false });
					});
				cy.wait(300, { log: false });
				cy.get("body", { log: false }).then(($body) => {
					if ($body.find('[role="listbox"]').length && attempt < 3) pick(attempt + 1);
				});
			};
			pick(1);
		});
	// The list closes with a short animation, and while it does the page takes no clicks.
	cy.get('[role="listbox"]', { log: false }).should("not.exist");
	cy.wait(150, { log: false });
	wait(pace().afterClickMs);
	return cy.window({ log: false }).then((win) => clearTarget(win));
}

// The address bar is not in the film, so the address a person types is shown in a chip, typed one key at
// a time, and the page is opened when it is complete.
export function typeAddress(path, options = {}) {
	return cy.then(() => {
		const delay = pace().typeDelayMs;
		cy.window({ log: false }).then((win) => {
			const chip = overlay(win).querySelector("#wk-address");
			chip.style.display = "block";
			chip.textContent = "";
			let shown = 0;
			if (delay === 0) {
				chip.textContent = path;
				return;
			}
			const timer = win.setInterval(() => {
				shown += 1;
				chip.textContent = path.slice(0, shown);
				if (shown >= path.length) win.clearInterval(timer);
			}, delay);
		});
		wait(delay * path.length + (delay ? 300 : 0));
		cy.visit(path, { failOnStatusCode: false, ...options });
	});
}

// The same chip again once the page has loaded (a page load takes it away).
export function showAddress(path) {
	return cy.window({ log: false }).then((win) => {
		const chip = overlay(win).querySelector("#wk-address");
		chip.style.display = "block";
		chip.textContent = path;
	});
}

// Open a screen from the navigation, as a person does. On a phone the navigation is the bottom bar, and
// the items it does not hold are in the drawer behind More.
export function goTo(key) {
	if (Cypress.env("WALK_VIEWPORT") === "phone") {
		cy.get("body").then(($body) => {
			if ($body.find(selector(`@phone-nav-${key}`)).filter(":visible").length) {
				click(`@phone-nav-${key}`);
				return;
			}
			click("@phone-more");
			// The drawer slides in; its items are clicked as soon as they exist.
			click(`@phone-nav-${key}`, { force: true });
		});
		return cy.get('[data-testid="sellos-phone-drawer"]').should("not.exist");
	}
	return click(`@nav-${key}`);
}

function titleCard(win, small, big) {
	const doc = win.document;
	overlay(win);
	const old = doc.getElementById("wk-card");
	if (old) old.remove();
	const card = doc.createElement("div");
	card.id = "wk-card";
	card.innerHTML =
		'<div class="wk-box"><div class="wk-small"></div><div class="wk-big"></div></div>';
	card.querySelector(".wk-small").textContent = small;
	card.querySelector(".wk-big").textContent = big;
	doc.body.appendChild(card);
}

function dropCard(win) {
	const card = win.document.getElementById("wk-card");
	if (card) card.remove();
}

// The person signs out with the button when the page has one. Either way the browser then leaves the
// app (a page that stays open keeps polling, and a late answer would set the old session cookie again)
// and holds nothing of the session.
function signOut() {
	cy.get("body", { log: false }).then(($body) => {
		const $button = $body.find(selector("@signout")).filter(":visible");
		if (!$button.length) return;
		cy.wrap($button.first(), { log: false }).click();
		cy.location("pathname", { timeout: 20000 }).should("match", /^\/login/);
	});
	cy.visit("/login");
	cy.clearAllCookies();
	cy.clearAllLocalStorage();
	cy.clearAllSessionStorage();
}

// Begin an act: the title card, then the person signs in (a Guest does not).
export function act(role, name, options = {}) {
	const spec = W.cfg.acts.find((a) => a.role === role && (!name || a.who === name)) || {};
	let who;
	cy.then(() => {
		who = fill(name || spec.who || ROLE_LABEL[role], W.vars);
		W.actNo += 1;
		W.actName = `${who}, ${ROLE_LABEL[role]}`;
		const small = `Act ${W.actNo} of ${W.cfg.acts.length}`;
		W.lines.push({
			n: W.step,
			act: W.actNo,
			who: W.actName,
			kind: "act",
			text: `${small}: ${W.actName}`,
			atMs: Date.now() - W.t0,
		});
		setVars({ who, role: ROLE_LABEL[role] });
		cy.window({ log: false }).then((win) => titleCard(win, small, W.actName));
		wait(pace().titleCardMs);
		cy.get("#wk-card .wk-small", { log: false }).should("contain.text", small);
		cy.get("#wk-card .wk-big", { log: false }).should("contain.text", who);
	});
	// A new person: the old person signs out (the button, as a person does; the server call when the page
	// has no such button on screen), and nothing of the session is left in the browser.
	signOut();
	if (role === "guest") {
		return cy.window({ log: false }).then((win) => dropCard(win));
	}
	// A person the story invited signs in with their own address, given as options.email (a string or a
	// function, because the story may only know it at run time).
	const emailNow = () => {
		const given = typeof options.email === "function" ? options.email() : options.email;
		return given || ROLE_USER[role](W.word);
	};
	cy.then(() => setVars({ email: emailNow() }));
	cy.visit("/login?redirect-to=/sellos");
	// If the last person's session is somehow still alive the app opens instead of the login page: end it
	// on the server, as the sign out button does, and ask for the login page again.
	cy.get("body").then(($body) => {
		if ($body.find("#login_email").length) return;
		cy.window({ log: false }).then((win) => {
			const token = [win.csrf_token, win.frappe && win.frappe.csrf_token].find(
				(value) => value && value !== "{{ csrf_token }}"
			);
			cy.request({
				url: "/api/method/logout",
				method: "POST",
				headers: token ? { "X-Frappe-CSRF-Token": token } : {},
				failOnStatusCode: false,
				log: false,
			});
		});
		cy.clearAllCookies();
		cy.visit("/login?redirect-to=/sellos");
	});
	cy.get("#login_email").should("be.visible");
	// The form is only a form until the page's own script has bound it: a click before that submits it
	// the plain way and reloads the page empty.
	cy.window({ log: false }).should((win) => {
		const form = win.document.querySelector(".form-login");
		const events = win.jQuery && win.jQuery._data(form, "events");
		expect(events && events.submit, "the login form is bound").to.exist;
	});
	say("signin", "#login_email");
	cy.then(() => slowType("#login_email", emailNow()));
	slowType("#login_password", PASSWORD);
	click('.form-login button[type="submit"]');
	cy.location("pathname", { timeout: 30000 }).should("match", /^\/sellos/);
	return cy.get(selector("@app-shell"), { timeout: 30000 }).should("be.visible");
}

// Run a server side helper of server/walkthrough_fixtures.py on the demo site. A site that is not a demo
// site is refused here, and again by the helper itself.
export function bench(method, kwargs) {
	const site = demoSite();
	const dir = Cypress.env("WALK_BENCH_DIR");
	const server = `${Cypress.config("projectRoot")}/cypress/walkthroughs/server`;
	const name = method.replace(/^walkthrough_fixtures\./, "");
	const args = kwargs ? ` '${JSON.stringify(kwargs)}'` : "";
	return cy
		.exec(
			`cd ${dir}/sites && ${dir}/env/bin/python ${server}/run_fixture.py ${site} ${name}${args}`,
			{
				log: false,
				timeout: 180000,
				failOnNonZeroExit: false,
			}
		)
		.then((result) => {
			if (result.code) {
				const text = `${result.stdout}\n${result.stderr}`
					.trim()
					.split("\n")
					.slice(-40)
					.join("\n");
				throw new Error(`${method} failed:\n${text}`);
			}
			const lines = result.stdout.trim().split("\n");
			const last = lines[lines.length - 1];
			try {
				return JSON.parse(last);
			} catch {
				return last;
			}
		});
}

// A signed in browser calling the app's own API, the way the page does, to set a story up or read
// back what a screen should show. It never replaces a beat: the story still clicks and asserts.
export function api(method, body) {
	return cy
		.getCookie("csrf_token", { log: false })
		.then(() =>
			cy.request({
				method: "POST",
				url: `/api/method/${method}`,
				body: body || {},
				failOnStatusCode: false,
				log: false,
			})
		)
		.then((response) => response);
}

export function end() {
	return cy.then(() => {
		const unused = Object.keys(W.cfg.captions).filter((key) => !W.used.has(key));
		const text = W.lines
			.map((line) => {
				if (line.kind === "act") return `\n${line.text}\n`;
				const label = line.kind === "must-not-see" ? "Must not see: " : "";
				const secs = (line.atMs / 1000).toFixed(1).padStart(6, " ");
				return `${secs}s  step ${String(line.n).padStart(2, "0")}  ${label}${line.text}`;
			})
			.join("\n");
		const header = [
			W.cfg.title,
			`Site: ${W.site}`,
			`Speed: ${Cypress.env("WALK_SPEED")}, screen: ${Cypress.env("WALK_VIEWPORT")}`,
			`Covers: ${W.cfg.covers.join(", ")}`,
			"",
		].join("\n");
		cy.task("walkTranscript", {
			story: W.cfg.story,
			lines: `${header}${text}\n`,
			json: JSON.stringify(
				{ story: W.cfg.story, title: W.cfg.title, covers: W.cfg.covers, lines: W.lines },
				null,
				2
			),
		});
		cy.then(() => {
			expect(unused, "captions in the data file that no step used").to.deep.equal([]);
		});
	});
}
