// A report, not a guard: which FLOW IDs in docs/regression/flows.md no walkthrough covers yet.
// A story covers a flow when the flow's ID is in the "covers" list of the story's data file
// (cypress/walkthroughs/stories/story*.json). It always exits 0; nothing fails because a flow is not
// covered. Usage: node coverage-report.js [--quiet]   (writes coverage.txt next to the videos)
const fs = require("fs");
const os = require("os");
const path = require("path");

const root = path.resolve(__dirname, "../../..");
const flowsFile = path.join(root, "docs/regression/flows.md");
const storiesDir = path.join(__dirname, "../stories");
const outDir = process.env.WALK_OUT || path.join(os.homedir(), "iespl-baseline", "walkthroughs");

const flows = [];
for (const line of fs.readFileSync(flowsFile, "utf8").split("\n")) {
	const match = /^FLOW (\S+) \| ([^|]+) \|/.exec(line);
	if (match) flows.push({ id: match[1], role: match[2].trim() });
}

const covered = new Map(); // flow id -> stories that walk all of it
const partly = new Map(); // flow id -> stories that walk part of it
const stories = [];
for (const file of fs
	.readdirSync(storiesDir)
	.filter((f) => /^story.*\.json$/.test(f))
	.sort()) {
	const story = JSON.parse(fs.readFileSync(path.join(storiesDir, file), "utf8"));
	stories.push(story.story);
	for (const id of story.covers || []) {
		if (!covered.has(id)) covered.set(id, []);
		covered.get(id).push(story.story);
	}
	for (const id of story.partial || []) {
		if (!partly.has(id)) partly.set(id, []);
		partly.get(id).push(story.story);
	}
}

const known = new Set(flows.map((f) => f.id));
const unknown = [...covered.keys(), ...partly.keys()].filter((id) => !known.has(id));
const onlyPartly = flows.filter((f) => !covered.has(f.id) && partly.has(f.id));
const missing = flows.filter((f) => !covered.has(f.id) && !partly.has(f.id));
const taskOf = (id) => id.replace(/-\d+$/, "");

const lines = [];
lines.push("Walkthrough coverage of docs/regression/flows.md");
lines.push(`Stories read: ${stories.length} (${stories.join(", ") || "none"})`);
lines.push(
	`Flows: ${flows.length}. Covered by a walkthrough: ${covered.size}. Walked in part: ${onlyPartly.length}. Not covered yet: ${missing.length}.`
);
lines.push(
	'A story lists a flow under "covers" when it asserts the flow\'s whole expected result with its own records, and under "partial" when it asserts part of it. This is a report, not a guard.'
);
if (unknown.length) {
	lines.push("");
	lines.push(
		`IDs a story lists that are not in flows.md (check the spelling): ${unknown.join(", ")}`
	);
}
if (onlyPartly.length) {
	lines.push("");
	lines.push(`Walked in part only: ${onlyPartly.map((f) => f.id).join(", ")}`);
}
lines.push("");
lines.push("Not covered yet, by task:");
const byTask = new Map();
for (const flow of missing) {
	const task = taskOf(flow.id);
	if (!byTask.has(task)) byTask.set(task, []);
	byTask.get(task).push(flow);
}
for (const [task, list] of byTask) {
	lines.push(
		`  ${task}: ${list.map((f) => `${f.id.slice(task.length + 1)} (${f.role})`).join(", ")}`
	);
}
const text = `${lines.join("\n")}\n`;

fs.mkdirSync(outDir, { recursive: true });
fs.writeFileSync(path.join(outDir, "coverage.txt"), text);
if (!process.argv.includes("--quiet")) process.stdout.write(text);
