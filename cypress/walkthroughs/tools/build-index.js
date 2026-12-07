// Build the index page of the walkthroughs: one card per story with its videos, its caption transcript
// and what it covers. Reads the output folder (~/iespl-baseline/walkthroughs by default) and the stories'
// data files. Also refreshes the coverage report. Usage: node build-index.js
const { execFileSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const outDir = process.env.WALK_OUT || path.join(os.homedir(), "iespl-baseline", "walkthroughs");
const storiesDir = path.join(__dirname, "../stories");
fs.mkdirSync(outDir, { recursive: true });
execFileSync("node", [path.join(__dirname, "coverage-report.js"), "--quiet"], {
	env: { ...process.env, WALK_OUT: outDir },
});

const esc = (text) =>
	String(text).replace(
		/[&<>"]/g,
		(c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])
	);
const files = fs.readdirSync(outDir);
const stories = fs
	.readdirSync(storiesDir)
	.filter((f) => /^story.*\.json$/.test(f))
	.sort()
	.map((f) => JSON.parse(fs.readFileSync(path.join(storiesDir, f), "utf8")));

const MODES = [
	["slow", "Slow (the film)"],
	["fast", "Fast (for checking)"],
	["slow-phone", "Slow, phone"],
	["fast-phone", "Fast, phone"],
];

const cards = stories.map((story) => {
	const rows = MODES.map(([suffix, label]) => {
		const base = `${story.story}-${suffix}`;
		const mp4 = files.includes(`${base}.mp4`) ? `${base}.mp4` : null;
		const failed = files.includes(`${base}-FAILED.mp4`) ? `${base}-FAILED.mp4` : null;
		const txt = files.includes(`${base}.txt`) ? `${base}.txt` : null;
		if (!mp4 && !failed && !txt) return "";
		const when = mp4
			? fs
					.statSync(path.join(outDir, mp4))
					.mtime.toISOString()
					.slice(0, 16)
					.replace("T", " ")
			: "";
		return `<tr><td>${esc(label)}</td><td>${
			mp4
				? `<a href="${mp4}">${mp4}</a>`
				: failed
				? `<b class="bad">failed: <a href="${failed}">${failed}</a></b>`
				: "none"
		}</td><td>${txt ? `<a href="${txt}">transcript</a>` : ""}</td><td>${esc(when)}</td></tr>`;
	}).join("");
	const slow = files.includes(`${story.story}-slow.mp4`) ? `${story.story}-slow.mp4` : null;
	return `<section><h2>${esc(story.title)}</h2>
<p class="meta">Company: ${esc(story.site)}. Acts: ${esc(
		story.acts.map((a) => a.who.replace(/\{buyer\}|\{partner\}/g, "the visitor")).join(", ")
	)}.</p>
<p class="meta">Covers: ${esc((story.covers || []).join(", "))}</p>
${slow ? `<video controls preload="metadata" src="${slow}"></video>` : ""}
<table><tr><th>Version</th><th>Video</th><th>Captions</th><th>Made</th></tr>${rows}</table></section>`;
});

const coverage = files.includes("coverage.txt")
	? esc(fs.readFileSync(path.join(outDir, "coverage.txt"), "utf8"))
	: "";
const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>SellOS walkthroughs</title>
<style>body{font:16px/1.5 system-ui,sans-serif;margin:0;background:#fff2dc;color:#17323a}main{max-width:980px;margin:0 auto;padding:24px 16px 64px}
h1{margin:0 0 4px}section{background:#fff;border-top:5px solid #0e7c7b;border-radius:10px;padding:16px 20px;margin:20px 0;box-shadow:0 2px 8px rgba(0,0,0,.08)}
.meta{margin:4px 0;color:#3f6767;font-size:14px}video{width:100%;margin:10px 0;border-radius:6px;background:#000}table{border-collapse:collapse;width:100%;font-size:14px}
td,th{text-align:left;padding:4px 8px;border-bottom:1px solid #e6dcc6}.bad{color:#c0392b}pre{background:#fff;padding:12px;border-radius:8px;overflow:auto;font-size:13px}</style></head>
<body><main><h1>SellOS walkthroughs</h1><p class="meta">Made on the demo companies (sellos_tenant_demo, port 8006). Index built ${new Date()
	.toISOString()
	.slice(0, 16)
	.replace("T", " ")} UTC.</p>
${cards.join("\n")}
<section><h2>Coverage of docs/regression/flows.md</h2><pre>${coverage}</pre></section></main></body></html>
`;
fs.writeFileSync(path.join(outDir, "index.html"), html);
console.log(`Index: ${path.join(outDir, "index.html")}`);
