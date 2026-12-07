// The walkthrough guard: a walkthrough runs only against sellos_tenant_demo<id>.localhost on port 8006.
// The demo sites hold users with a published password, so anything else is refused, before a page is
// opened and before a request is sent. cypress.config.js, walk.sh and this file all hold the rule.
const DEMO_HOST = /^sellos_tenant_demo[a-z0-9]*\.localhost$/;
const DEMO_PORT = "8006";

export function demoSiteOf(url) {
	let parsed;
	try {
		parsed = new URL(url, Cypress.config("baseUrl"));
	} catch {
		throw new Error(`Refusing the address ${url}: it is not a web address.`);
	}
	if (
		parsed.protocol !== "http:" ||
		!DEMO_HOST.test(parsed.hostname) ||
		parsed.port !== DEMO_PORT
	) {
		throw new Error(
			`Refusing ${parsed.origin}. Walkthroughs run only on sellos_tenant_demo<id>.localhost, port ${DEMO_PORT}.`
		);
	}
	return parsed.hostname;
}

export function demoSite() {
	return demoSiteOf(Cypress.config("baseUrl"));
}

// Check the base address once, then every visit and request. A relative path is always fine: it
// is joined to the base address that was just checked.
export function installGuard() {
	demoSite();
	for (const command of ["visit", "request"]) {
		Cypress.Commands.overwrite(command, (original, ...args) => {
			const first = args[0];
			const url = typeof first === "string" ? first : first && first.url;
			if (url) demoSiteOf(url);
			return original(...args);
		});
	}
}
