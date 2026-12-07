// Make the browser show only the app, full size, so the film has no Cypress reporter, URL bar or
// scaled frame in it. The runner is the top window of the spec; its page is restyled, nothing is
// removed, so Cypress runs as before.
const CSS = `
#resizable-panels-root > div:not(:last-child) { display: none !important; }
#resizable-panels-root > div:last-child { width: 100vw !important; background: #0b2b2c !important; }
#resizable-panels-root > div:last-child > div:first-child { display: none !important; }
#resizable-panels-root > div:last-child > div.h-0 { padding: 0 !important; }
.screenshot-height-container { position: fixed !important; inset: 0 !important; width: 100vw !important; height: 100vh !important; }
#unified-runner.viewport { position: fixed !important; left: 0 !important; top: 0 !important; margin: 0 !important; transform: none !important;
  width: 100vw !important; height: 100vh !important; }
#unified-runner.viewport iframe.aut-iframe { width: 100% !important; height: 100% !important; }
`;

// A phone is 390 px wide. The browser window cannot be narrower than about 500, so the app's frame is
// narrowed to 390 and centred on a dark background.
const PHONE_CSS = `
.screenshot-height-container { inset: 0 auto 0 50% !important; width: 390px !important; transform: translateX(-50%) !important; }
#unified-runner.viewport { width: 390px !important; }
`;

export function cleanScreen() {
	try {
		const top = window.top.document;
		if (top.getElementById("wk-clean")) return;
		const style = top.createElement("style");
		style.id = "wk-clean";
		style.textContent = CSS + (Cypress.env("WALK_VIEWPORT") === "phone" ? PHONE_CSS : "");
		top.head.appendChild(style);
		window.top.dispatchEvent(new Event("resize"));
	} catch {
		// Not the runner (open mode in a different layout): the film is just less clean.
	}
}
