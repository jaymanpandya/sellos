// The flow builder's data (SOS-WA-4). A flow is stored data, `{ start, steps: [{ id, type, ... }] }`, the same
// Flow Version graph the engine runs (sellos/whatsapp/flows/steps.py). Everything here is a pure function of the
// graph and the step schemas the server sends (`flow_step_schemas`), so the canvas, the side panel and the
// pickers can be tested without a browser page. The server stays the judge: it checks the whole graph on every
// save, and these checks only tell the person early, field by field.

export const MAX_STEPS = 200;
const ID = /^[a-z][a-z0-9_]{0,39}$/;
const KEY = /^[a-z][a-z0-9_]{0,29}$/;
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;
const LINK = /^https:\/\/\S+$/;
export const TRIGGER_ID = "trigger";
const GRID = 20;

// What a new step of each type starts with, so it is a sensible step from the first moment.
const DEFAULTS = {
	trigger: { kind: "keyword" },
	send_message: { content: "text" },
	ask: { input: "text" },
	wait: { for: "reply" },
	assign: { to: "user" },
};

const clone = (value) => JSON.parse(JSON.stringify(value));
const isBlank = (value) =>
	value === undefined ||
	value === null ||
	value === "" ||
	(Array.isArray(value) && !value.length) ||
	(typeof value === "object" && !Array.isArray(value) && !Object.keys(value).length);

export function emptyGraph() {
	return {
		start: TRIGGER_ID,
		steps: [
			{ id: TRIGGER_ID, type: "trigger", ...DEFAULTS.trigger, position: { x: 80, y: 80 } },
		],
	};
}

export const stepById = (graph, id) => graph.steps.find((s) => s.id === id) || null;

// The step types the palette offers: every type but the trigger, which a flow has exactly once.
export function paletteFrom(schemas) {
	return Object.entries(schemas?.steps || {})
		.filter(([type]) => type !== "trigger")
		.map(([type, spec]) => ({ type, label: spec.label }));
}

export function newStepId(graph, type) {
	const used = new Set(graph.steps.map((s) => s.id));
	for (let n = 1; ; n += 1) {
		const id = `${type}_${n}`;
		if (!used.has(id)) return id;
	}
}

// Place a new step where it does not sit on another one.
function freePosition(graph, wanted) {
	let { x, y } = wanted || { x: 80, y: 80 };
	const taken = (p) =>
		graph.steps.some((s) => s.position && s.position.x === p.x && s.position.y === p.y);
	while (taken({ x, y })) {
		x += GRID;
		y += GRID;
	}
	return { x, y };
}

export function addStep(graph, type, position, schemas) {
	if (type === "trigger") throw new Error("A flow has exactly one trigger.");
	if (schemas && !schemas.steps[type]) throw new Error(`Unknown step type ${type}.`);
	if (graph.steps.length >= MAX_STEPS) throw new Error(`A flow has at most ${MAX_STEPS} steps.`);
	const next = clone(graph);
	next.steps.push({
		id: newStepId(graph, type),
		type,
		...clone(DEFAULTS[type] || {}),
		position: freePosition(graph, position),
	});
	return next;
}

export function moveStep(graph, id, position) {
	const next = clone(graph);
	const step = stepById(next, id);
	if (!step) return next;
	step.position = { x: Math.round(position.x), y: Math.round(position.y) };
	return next;
}

// Delete a step and everything that pointed at it. The trigger is the start and cannot be deleted.
export function deleteStep(graph, id) {
	if (id === graph.start) throw new Error("The trigger starts the flow and cannot be deleted.");
	const next = clone(graph);
	next.steps = next.steps.filter((s) => s.id !== id);
	for (const step of next.steps) {
		if (step.next === id) delete step.next;
		if (step.else === id) delete step.else;
		for (const b of step.branches || []) if (b.next === id) delete b.next;
		for (const o of step.options || []) if (o.next === id) delete o.next;
		for (const [label, target] of Object.entries(step.routes || {}))
			if (target === id) delete step.routes[label];
		if (step.routes && !Object.keys(step.routes).length) delete step.routes;
	}
	return next;
}

// -- connections ---------------------------------------------------------------------------------------------
// Each way out of a step is a handle: "next", "else", "branch:<n>", "option:<n>" or "route:<label>".

export function outputsOf(step, schemas) {
	const spec = schemas?.steps?.[step.type];
	if (!spec) return [];
	const out = [];
	if (step.type === "branch") {
		(step.branches || []).forEach((_, n) =>
			out.push({ id: `branch:${n}`, label: `If ${n + 1}` })
		);
		out.push({ id: "else", label: "Otherwise" });
		return out;
	}
	if (step.type === "ask" && ["buttons", "list"].includes(step.input)) {
		(step.options || []).forEach((o, n) =>
			out.push({ id: `option:${n}`, label: o.title || `Choice ${n + 1}` })
		);
	}
	if (step.type === "ai" && step.task === "classify") {
		(step.labels || []).forEach((label) => out.push({ id: `route:${label}`, label }));
	}
	if (spec.has_next) out.push({ id: "next", label: out.length ? "Others" : "Next" });
	return out;
}

const targetOf = (step, handle) => {
	if (handle === "next") return step.next;
	if (handle === "else") return step.else;
	const [kind, rest] = handle.split(/:(.*)/s);
	if (kind === "branch") return (step.branches || [])[Number(rest)]?.next;
	if (kind === "option") return (step.options || [])[Number(rest)]?.next;
	if (kind === "route") return (step.routes || {})[rest];
	return undefined;
};

function setTarget(step, handle, target) {
	if (handle === "next") step.next = target;
	else if (handle === "else") step.else = target;
	else {
		const [kind, rest] = handle.split(/:(.*)/s);
		if (kind === "branch") step.branches[Number(rest)].next = target;
		else if (kind === "option") step.options[Number(rest)].next = target;
		else if (kind === "route") step.routes = { ...(step.routes || {}), [rest]: target };
	}
}

export function edgesOf(graph, schemas) {
	const edges = [];
	for (const step of graph.steps) {
		for (const handle of outputsOf(step, schemas)) {
			const target = targetOf(step, handle.id);
			if (target && stepById(graph, target))
				edges.push({
					id: `${step.id}__${handle.id}__${target}`,
					source: step.id,
					sourceHandle: handle.id,
					target,
				});
		}
	}
	return edges;
}

// Connect one way out of a step to another step. A way out has one target: connecting it again replaces it.
export function connect(graph, source, handle, target, schemas) {
	const from = stepById(graph, source);
	const to = stepById(graph, target);
	if (!from || !to) throw new Error("Both steps must exist.");
	if (source === target) throw new Error("A step cannot go to itself.");
	if (to.type === "trigger") throw new Error("Nothing goes back to the trigger.");
	if (!outputsOf(from, schemas).some((o) => o.id === handle))
		throw new Error("That step has no such way out.");
	const next = clone(graph);
	setTarget(stepById(next, source), handle, target);
	return next;
}

export function disconnect(graph, source, handle) {
	const next = clone(graph);
	const step = stepById(next, source);
	if (!step) return next;
	if (handle === "next") delete step.next;
	else if (handle === "else") delete step.else;
	else {
		const [kind, rest] = handle.split(/:(.*)/s);
		if (kind === "branch") delete step.branches[Number(rest)].next;
		else if (kind === "option") delete step.options[Number(rest)].next;
		else if (kind === "route") delete step.routes[rest];
	}
	return next;
}

// -- editing a step ------------------------------------------------------------------------------------------

// Set fields of a step. A blank value removes the field, so the saved step holds only what it needs.
export function updateStep(graph, id, patch) {
	const next = clone(graph);
	const step = stepById(next, id);
	if (!step) return next;
	for (const [key, value] of Object.entries(patch)) {
		if (isBlank(value)) delete step[key];
		else step[key] = value;
	}
	return next;
}

// The fields the side panel shows for a step as it stands now: a field that does not apply to the step's
// own choice (a link on a text message) is not offered.
export function visibleFields(step, schemas) {
	const spec = schemas?.steps?.[step.type];
	if (!spec) return [];
	const all = Object.keys(spec.fields);
	const only = (names) => all.filter((n) => names.includes(n));
	switch (step.type) {
		case "trigger": {
			const rule = schemas.trigger_kinds?.[step.kind] || { needs: [], may: [] };
			return ["kind", ...only([...rule.needs, ...rule.may])];
		}
		case "send_message": {
			const byContent = {
				text: ["text"],
				image: ["link", "text"],
				document: ["link", "filename", "text"],
				location: ["latitude", "longitude", "place", "address"],
			};
			return [
				"content",
				...only(byContent[step.content] || []),
				"fallback_template",
				"fallback_parameters",
			].filter((n) => n === "content" || all.includes(n));
		}
		case "ask":
			return only([
				"key",
				"question",
				"input",
				...(step.input === "buttons" || step.input === "list" ? ["options"] : []),
				...(step.input === "list" ? ["button"] : []),
				"save_to",
				"max_retries",
				"on_no_answer",
				"fallback_template",
				"fallback_parameters",
			]);
		case "wait":
			return only(["for", ...(step.for === "time" ? ["minutes", "hours", "days"] : [])]);
		case "assign":
			return only(["to", ...(step.to === "team" ? ["team"] : ["user"])]);
		case "ai":
			return only([
				"instruction",
				"task",
				"data",
				...(step.task === "classify" ? ["labels"] : []),
				"key",
				"on_failure",
				...(step.on_failure === "reply" ? ["fallback_text"] : []),
			]);
		case "send_template":
			return only(["template", "parameters"]);
		default:
			return all;
	}
}

// -- checking a field as it is typed -------------------------------------------------------------------------
// The same rules as steps.py `_check_value`, in the same words. "" means the value is fine.

const TEXT_LIMIT = { text: 4096, short: 140, key: 60 };

export function fieldProblem(spec, value, label = "This") {
	if (isBlank(value)) return spec.required ? `${label} is needed.` : "";
	const { kind } = spec;
	if (kind in TEXT_LIMIT) {
		if (typeof value !== "string" || !value.trim()) return `${label} must be words.`;
		if (value.length > (spec.max_length || TEXT_LIMIT[kind])) return `${label} is too long.`;
		if (kind === "key" && !KEY.test(value))
			return `${label} is lower case letters, digits and underscores.`;
	} else if (kind === "int" || kind === "number") {
		const n = typeof value === "number" ? value : Number(value);
		if (
			typeof value === "boolean" ||
			Number.isNaN(n) ||
			(kind === "int" && !Number.isInteger(n))
		)
			return `${label} must be a number.`;
		if (n < (spec.min ?? -1e9) || n > (spec.max ?? 1e9)) return `${label} is out of range.`;
	} else if (kind === "choice") {
		if (!spec.choices.includes(value))
			return `${label} must be one of: ${spec.choices.join(", ")}.`;
	} else if (kind === "link") {
		if (typeof value !== "string" || !LINK.test(value) || value.length > 2000)
			return `${label} must be an https link.`;
	} else if (kind === "time") {
		if (typeof value !== "string" || !TIME.test(value))
			return `${label} must be a time like 09:30.`;
	} else if (kind === "text_list") {
		if (!Array.isArray(value) || value.length > spec.max_items)
			return `${label} must be a list of up to ${spec.max_items}.`;
		if (value.some((v) => typeof v !== "string" || !v.trim() || v.length > spec.max_length))
			return `${label} has an entry that is empty or too long.`;
	} else if (kind === "options") {
		return optionsProblem(spec, value, label);
	}
	return "";
}

function optionsProblem(spec, value, label) {
	if (!Array.isArray(value) || value.length > spec.max_items)
		return `${label} must be a list of up to ${spec.max_items}.`;
	const ids = new Set();
	for (const option of value) {
		if (!option.id) return "Each choice needs an id.";
		if (!option.title || !option.title.trim() || option.title.length > 24)
			return "A choice title is 1 to 24 characters.";
		if (ids.has(option.id)) return "Two choices have the same id.";
		ids.add(option.id);
	}
	return "";
}

const FIELD_LABELS = {
	kind: "The trigger kind",
	keywords: "The keywords",
	reply_ids: "The reply ids",
	days_before: "The days before",
	question: "The question",
	key: "The answer name",
	text: "The message",
	link: "The link",
	template: "The template",
	instruction: "The instruction",
	title: "The title",
};
export const fieldLabel = (name) =>
	FIELD_LABELS[name] || `${name.charAt(0).toUpperCase()}${name.slice(1).replace(/_/g, " ")}`;

// Every problem with one step, by field: { field: "words" }. A field the step's own choice hides is not
// checked, and what the step type needs beyond a single field is checked last (as the server does).
export function stepProblems(step, schemas) {
	const spec = schemas?.steps?.[step.type];
	if (!spec) return { type: `Step ${step.id} has the unknown type ${step.type}.` };
	const problems = {};
	const shown = new Set(visibleFields(step, schemas));
	for (const [name, fieldSpec] of Object.entries(spec.fields)) {
		if (!shown.has(name)) continue;
		const text = fieldProblem(fieldSpec, step[name], fieldLabel(name));
		if (text) problems[name] = text;
	}
	if (Object.keys(problems).length) return problems;
	crossChecks(step, problems, schemas);
	return problems;
}

function crossChecks(step, problems, schemas) {
	if (step.type === "trigger") {
		for (const key of schemas?.trigger_kinds?.[step.kind]?.needs || [])
			if (isBlank(step[key])) problems[key] = `${fieldLabel(key)} is needed.`;
	}
	if (step.type === "send_message" && step.content === "location") {
		if (step.latitude === undefined || step.longitude === undefined)
			problems.latitude = "A location needs a latitude and a longitude.";
	}
	if (step.type === "send_message" && step.content === "text" && !step.text)
		problems.text = "A text message needs its words.";
	if (step.type === "ask" && ["buttons", "list"].includes(step.input)) {
		const limit = step.input === "buttons" ? 3 : 10;
		if (!(step.options || []).length)
			problems.options = `A question with ${step.input} needs its choices.`;
		else if (step.options.length > limit)
			problems.options = `A question with ${step.input} has at most ${limit} choices.`;
		if (step.input === "list" && !step.button)
			problems.button = "A list question needs the words on its button.";
	}
	if (step.type === "ask" && step.save_to) {
		const own = step.save_to === `answer.${step.key}`;
		if (!own && !step.save_to.startsWith("lead."))
			problems.save_to = `An answer is saved to one of the lead's own fields, not ${step.save_to}.`;
	}
	if (step.type === "wait" && step.for === "time") {
		const total = ["minutes", "hours", "days"].reduce(
			(sum, u) => sum + Number(step[u] || 0),
			0
		);
		if (total <= 0) problems.minutes = "A wait for a time needs minutes, hours or days.";
	}
	if (step.type === "assign") {
		if (step.to === "user" && !step.user)
			problems.user = "Assigning to an agent needs the agent.";
		if (step.to === "team" && !step.team)
			problems.team = "Assigning to a team needs the team.";
	}
	if (step.type === "update_lead" && isBlank(step.fields) && !step.stage)
		problems.fields = "Update the lead needs a field or a stage.";
	if (
		step.type === "create_site_visit" &&
		Boolean(step.at) !== (step.days_from_now !== undefined)
	)
		problems.at = "A site visit needs both the day and the time.";
	if (step.type === "branch") {
		if (!(step.branches || []).length)
			problems.branches = "A branch needs at least one condition.";
		else if (step.branches.some((b) => !b.next))
			problems.branches = "Each condition needs a step to go to: connect it on the canvas.";
	}
	if (step.type === "ai" && step.task === "classify") {
		const labels = step.labels || [];
		if (labels.length < 2 || labels.length > 12)
			problems.labels = "A classification needs 2 to 12 labels.";
		else if (labels.some((l) => !KEY.test(l)))
			problems.labels = "Labels are lower case letters, digits and underscores.";
	}
}

// The problems of the whole graph, step by step, for the save button: [{ step, label, field, text }].
export function graphProblems(graph, schemas) {
	const out = [];
	for (const step of graph.steps) {
		const label = step.label || schemas?.steps?.[step.type]?.label || step.type;
		for (const [field, text] of Object.entries(stepProblems(step, schemas)))
			out.push({ step: step.id, label, field, text });
	}
	return out;
}

// What the server's validator (SOS-WA-5) found, grouped by the step each problem belongs to:
// { stepId: [{ severity, kind, text, fix }] }. Errors come before warnings. A problem with no step (the graph
// itself is not well formed) is under the key "" and is shown with the flow, not on a step.
export function issuesByStep(validation) {
	const out = {};
	for (const list of [validation?.errors || [], validation?.warnings || []])
		for (const p of list) (out[p.step || ""] ||= []).push(p);
	return out;
}

export const issueCounts = (validation) => ({
	errors: validation?.errors?.length || 0,
	warnings: validation?.warnings?.length || 0,
});

// -- pickers -------------------------------------------------------------------------------------------------

// The number of variables a template body takes: {{1}}, {{2}} ... (the highest number).
export function templateVariables(body) {
	const numbers = [...String(body || "").matchAll(/{{\s*(\d+)\s*}}/g)].map((m) => Number(m[1]));
	return numbers.length ? Math.max(...numbers) : 0;
}

// Only a template the provider approved and the company has switched on is offered.
export function templateOptions(templates) {
	return (templates || [])
		.filter((t) => t.status === "Approved" && Number(t.enabled) === 1)
		.map((t) => ({
			value: t.name,
			label: `${t.name} (${t.language})`,
			language: t.language,
			variables: templateVariables(t.body),
			body: t.body,
		}));
}

// The fields a text may carry: {{name}}, {{answer.<key>}} for each question in the flow, {{lead.<field>}}.
export function tokenOptions(graph, schemas) {
	const answers = graph.steps
		.filter((s) => s.type === "ask" && s.key)
		.map((s) => ({ value: `{{answer.${s.key}}}`, label: `Answer: ${s.key}` }));
	const lead = (schemas?.lead_fields_readable || []).map((f) => ({
		value: `{{lead.${f}}}`,
		label: `Lead: ${fieldLabel(f)}`,
	}));
	return [{ value: "{{name}}", label: "The person's name" }, ...answers, ...lead];
}

// The fields a branch condition may read, and the lead fields an answer or an update may write.
export function conditionFieldOptions(graph, schemas) {
	return [
		{ value: "message.text", label: "The message text" },
		{ value: "message.intent", label: "The message intent" },
		...graph.steps
			.filter((s) => s.type === "ask" && s.key)
			.map((s) => ({ value: `answer.${s.key}`, label: `Answer: ${s.key}` })),
		...(schemas?.lead_fields_readable || []).map((f) => ({
			value: `lead.${f}`,
			label: `Lead: ${fieldLabel(f)}`,
		})),
	];
}

export const leadFieldOptions = (schemas, list = "lead_fields_writable") =>
	(schemas?.[list] || []).map((f) => ({ value: f, label: fieldLabel(f) }));

export const CONDITION_LABELS = {
	eq: "is",
	ne: "is not",
	contains: "contains",
	in: "is one of",
	gt: "is more than",
	gte: "is at least",
	lt: "is less than",
	lte: "is at most",
	empty: "is empty",
	not_empty: "is not empty",
};

export function conditionProblem(when, schemas) {
	if (!when || !when.field) return "Pick the field to look at.";
	if (!(schemas?.condition_ops || []).includes(when.op)) return "Pick how to compare it.";
	if (
		!["empty", "not_empty"].includes(when.op) &&
		(when.value === undefined || when.value === "")
	)
		return "A condition needs a value.";
	return "";
}

export function slug(text) {
	return String(text || "")
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, "_")
		.replace(/^_+|_+$/g, "")
		.slice(0, 40);
}

// -- the canvas ------------------------------------------------------------------------------------------------

export function nodesOf(graph) {
	return graph.steps.map((step, n) => ({
		id: step.id,
		type: "step",
		position: step.position || { x: 80 + (n % 4) * 260, y: 80 + Math.floor(n / 4) * 180 },
		data: { id: step.id },
	}));
}

export function summaryOf(step) {
	const first = (...names) => names.map((n) => step[n]).find((v) => !isBlank(v));
	const text = first(
		"text",
		"question",
		"title",
		"instruction",
		"template",
		"note",
		"reason",
		"project_name"
	);
	if (step.type === "trigger") return (step.keywords || []).join(", ") || step.kind || "";
	return text ? String(text).slice(0, 80) : "";
}
