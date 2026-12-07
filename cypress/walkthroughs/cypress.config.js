// Cypress config for the visual walkthroughs. It is separate from cypress.config.js, which the gate
// uses, and its specs live in cypress/walkthroughs/stories, which the gate never runs.
// Run with cypress/walkthroughs/walk.sh. See cypress/walkthroughs/README.md.
const fs = require("fs");
const os = require("os");
const path = require("path");

// The only hosts a walkthrough may touch: the demo sites, on the demo server's port. The same rule
// is checked again in support/guard.js, in walk.sh and on every visit and request.
const DEMO_ORIGIN = /^http:\/\/sellos_tenant_demo[a-z0-9]*\.localhost:8006$/;

const baseUrl = (
	process.env.CYPRESS_baseUrl || "http://sellos_tenant_demoalpha.localhost:8006"
).replace(/\/$/, "");
if (!DEMO_ORIGIN.test(baseUrl)) {
	throw new Error(
		`Refusing ${baseUrl}. Walkthroughs run only on sellos_tenant_demo<id>.localhost, port 8006.`
	);
}

const speed = process.env.WALK_SPEED === "fast" ? "fast" : "slow";
const phone = process.env.WALK_VIEWPORT === "phone";
const outDir = process.env.WALK_OUT || path.join(os.homedir(), "iespl-baseline", "walkthroughs");
const here = __dirname;
// The film is the whole browser window with nothing of Cypress in it (support/clean_screen.js hides the
// runner), so the window is the size of the screen being shown: a laptop, or a phone.
const screen = phone ? { width: 390, height: 844 } : { width: 1400, height: 900 };

module.exports = {
	defaultCommandTimeout: 20000,
	pageLoadTimeout: 30000,
	video: true,
	videoCompression: 20,
	videosFolder: path.join(here, ".videos"),
	screenshotsFolder: path.join(here, ".screenshots"),
	screenshotOnRunFailure: true,
	viewportWidth: screen.width,
	viewportHeight: screen.height,
	retries: { runMode: 0, openMode: 0 },
	env: {
		WALK_SPEED: speed,
		WALK_VIEWPORT: phone ? "phone" : "desktop",
		WALK_OUT: outDir,
		WALK_BENCH_DIR: process.env.WALK_BENCH_DIR || path.join(os.homedir(), "iespl-bench"),
	},
	e2e: {
		baseUrl,
		specPattern: "cypress/walkthroughs/stories/*.cy.js",
		supportFile: "cypress/walkthroughs/support/e2e.js",
		testIsolation: false,
		setupNodeEvents(on) {
			on("before:browser:launch", (browser, launchOptions) => {
				if (browser.family === "chromium") {
					launchOptions.args.push(`--window-size=${screen.width},${screen.height}`);
					launchOptions.args.push("--force-device-scale-factor=1");
				}
				return launchOptions;
			});
			const suffix = `${speed}${phone ? "-phone" : ""}`;
			on("task", {
				// The transcript of a story: one line per caption, written next to its video.
				walkTranscript({ story, lines, json }) {
					fs.mkdirSync(outDir, { recursive: true });
					fs.writeFileSync(path.join(outDir, `${story}-${suffix}.txt`), lines);
					fs.writeFileSync(path.join(outDir, `${story}-${suffix}.json`), json);
					return null;
				},
			});
			// Keep the MP4 of a finished story under its story name, in the output folder.
			on("after:spec", (spec, results) => {
				const video = results && results.video;
				if (!video || !fs.existsSync(video)) return;
				const story = path.basename(spec.name).replace(/\.cy\.js$/, "");
				// A story that failed leaves a video marked FAILED, never one that looks finished.
				const failed = results.stats && results.stats.failures > 0;
				fs.mkdirSync(outDir, { recursive: true });
				fs.copyFileSync(
					video,
					path.join(outDir, `${story}-${suffix}${failed ? "-FAILED" : ""}.mp4`)
				);
			});
		},
	},
};
