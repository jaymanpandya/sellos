// SOS-WA-4: the builder's canvas and picker logic as component tests. The functions are pure (the canvas and the
// side panel call them), so they run here with the step schemas as the server sends them, saved as data: no
// page, no live call to Meta or a model.
import {
	addStep,
	connect,
	conditionFieldOptions,
	conditionProblem,
	deleteStep,
	disconnect,
	edgesOf,
	emptyGraph,
	fieldProblem,
	graphProblems,
	issueCounts,
	issuesByStep,
	moveStep,
	outputsOf,
	paletteFrom,
	stepById,
	stepProblems,
	templateOptions,
	templateVariables,
	tokenOptions,
	updateStep,
	visibleFields,
} from "../../../frontend/src/whatsapp/flowGraph";

const f = (kind, required = false, extra = {}) => ({ kind, required, ...extra });
const SCHEMAS = {
	steps: {
		trigger: {
			label: "Trigger",
			has_next: true,
			fields: {
				kind: f("choice", true, { choices: ["keyword", "new_lead"] }),
				keywords: f("text_list", false, { max_items: 30, max_length: 60 }),
				sources: f("text_list", false, { max_items: 30, max_length: 140 }),
			},
		},
		send_message: {
			label: "Send a message",
			has_next: true,
			fields: {
				content: f("choice", true, { choices: ["text", "image", "document", "location"] }),
				text: f("text", false, { max_length: 1024 }),
				link: f("link"),
				filename: f("short"),
				latitude: f("number", false, { min: -90, max: 90 }),
				longitude: f("number", false, { min: -180, max: 180 }),
			},
		},
		send_template: {
			label: "Send an approved template",
			has_next: true,
			fields: {
				template: f("key", true),
				parameters: f("text_list", false, { max_items: 10, max_length: 300 }),
			},
		},
		ask: {
			label: "Ask a question",
			has_next: true,
			fields: {
				key: f("key", true),
				question: f("text", true, { max_length: 1024 }),
				input: f("choice", true, { choices: ["text", "buttons", "list"] }),
				options: f("options", false, { max_items: 10 }),
				button: f("short"),
				save_to: f("short"),
			},
		},
		branch: {
			label: "Branch on a condition",
			has_next: false,
			fields: { branches: f("branches", true), else: f("ref") },
		},
		wait: {
			label: "Wait",
			has_next: true,
			fields: {
				for: f("choice", true, { choices: ["time", "reply"] }),
				minutes: f("int", false, { min: 0, max: 43200 }),
				hours: f("int", false, { min: 0, max: 720 }),
				days: f("int", false, { min: 0, max: 30 }),
			},
		},
		assign: {
			label: "Assign to an agent or team",
			has_next: true,
			fields: {
				to: f("choice", true, { choices: ["user", "team"] }),
				user: f("short"),
				team: f("short"),
			},
		},
		end: { label: "End", has_next: false, fields: { reason: f("short") } },
	},
	trigger_kinds: {
		keyword: { needs: ["keywords"], may: [] },
		new_lead: { needs: [], may: ["sources"] },
	},
	condition_ops: ["eq", "ne", "contains", "in", "empty", "not_empty"],
	lead_fields_writable: ["budget_max", "notes"],
	lead_fields_readable: ["budget_max", "notes", "stage"],
};

context("SOS-WA-4: the flow canvas logic", () => {
	it("starts with one trigger and offers every step type but the trigger", () => {
		const graph = emptyGraph();
		expect(graph.steps).to.have.length(1);
		expect(graph.start).to.eq(graph.steps[0].id);
		expect(paletteFrom(SCHEMAS).map((p) => p.type)).to.not.include("trigger");
		expect(paletteFrom(SCHEMAS).map((p) => p.type)).to.include("send_message");
	});

	it("adds steps with their own ids and defaults, never on top of each other, and never a second trigger", () => {
		let graph = addStep(emptyGraph(), "send_message", { x: 80, y: 80 }, SCHEMAS);
		graph = addStep(graph, "send_message", { x: 80, y: 80 }, SCHEMAS);
		const [, a, b] = graph.steps;
		expect([a.id, b.id]).to.deep.equal(["send_message_1", "send_message_2"]);
		expect(a.content).to.eq("text");
		expect(a.position).to.not.deep.equal(b.position);
		expect(() => addStep(graph, "trigger", null, SCHEMAS)).to.throw("exactly one trigger");
		expect(() => addStep(graph, "teleport", null, SCHEMAS)).to.throw("Unknown step type");
	});

	it("connects steps, replaces a connection, refuses a loop to itself and a way into the trigger, and cuts one", () => {
		let graph = addStep(emptyGraph(), "send_message", null, SCHEMAS);
		graph = addStep(graph, "end", null, SCHEMAS);
		graph = connect(graph, "trigger", "next", "send_message_1", SCHEMAS);
		graph = connect(graph, "send_message_1", "next", "end_1", SCHEMAS);
		expect(
			edgesOf(graph, SCHEMAS).map((e) => [e.source, e.sourceHandle, e.target])
		).to.deep.equal([
			["trigger", "next", "send_message_1"],
			["send_message_1", "next", "end_1"],
		]);
		graph = connect(graph, "trigger", "next", "end_1", SCHEMAS);
		expect(stepById(graph, "trigger").next).to.eq("end_1");
		expect(() => connect(graph, "end_1", "next", "send_message_1", SCHEMAS)).to.throw(
			"no such way out"
		);
		expect(() => connect(graph, "send_message_1", "next", "send_message_1", SCHEMAS)).to.throw(
			"itself"
		);
		expect(() => connect(graph, "send_message_1", "next", "trigger", SCHEMAS)).to.throw(
			"trigger"
		);
		graph = disconnect(graph, "trigger", "next");
		expect(stepById(graph, "trigger").next).to.eq(undefined);
	});

	it("gives a branch, a question with choices and a classification a way out for each choice", () => {
		let graph = addStep(emptyGraph(), "branch", null, SCHEMAS);
		graph = updateStep(graph, "branch_1", {
			branches: [{ when: { field: "message.text", op: "eq", value: "a" } }],
		});
		expect(outputsOf(stepById(graph, "branch_1"), SCHEMAS).map((o) => o.id)).to.deep.equal([
			"branch:0",
			"else",
		]);
		graph = addStep(graph, "end", null, SCHEMAS);
		graph = connect(graph, "branch_1", "branch:0", "end_1", SCHEMAS);
		expect(stepById(graph, "branch_1").branches[0].next).to.eq("end_1");
		graph = connect(graph, "branch_1", "else", "end_1", SCHEMAS);
		expect(stepById(graph, "branch_1").else).to.eq("end_1");
		graph = addStep(graph, "ask", null, SCHEMAS);
		graph = updateStep(graph, "ask_1", {
			input: "buttons",
			options: [
				{ id: "y", title: "Yes" },
				{ id: "n", title: "No" },
			],
		});
		expect(outputsOf(stepById(graph, "ask_1"), SCHEMAS).map((o) => o.id)).to.deep.equal([
			"option:0",
			"option:1",
			"next",
		]);
		graph = connect(graph, "ask_1", "option:1", "end_1", SCHEMAS);
		expect(stepById(graph, "ask_1").options[1].next).to.eq("end_1");
	});

	it("moves a step and deletes a step with every connection that pointed at it, but never the trigger", () => {
		let graph = addStep(emptyGraph(), "send_message", null, SCHEMAS);
		graph = addStep(graph, "end", null, SCHEMAS);
		graph = connect(graph, "trigger", "next", "send_message_1", SCHEMAS);
		graph = connect(graph, "send_message_1", "next", "end_1", SCHEMAS);
		graph = moveStep(graph, "end_1", { x: 400.4, y: 120.6 });
		expect(stepById(graph, "end_1").position).to.deep.equal({ x: 400, y: 121 });
		graph = deleteStep(graph, "send_message_1");
		expect(graph.steps.map((s) => s.id)).to.deep.equal(["trigger", "end_1"]);
		expect(stepById(graph, "trigger").next).to.eq(undefined);
		expect(edgesOf(graph, SCHEMAS)).to.have.length(0);
		expect(() => deleteStep(graph, "trigger")).to.throw("cannot be deleted");
	});

	it("edits a step: a blank value removes the field, and the panel shows only what applies", () => {
		let graph = addStep(emptyGraph(), "send_message", null, SCHEMAS);
		graph = updateStep(graph, "send_message_1", { text: "Hello {{name}}" });
		expect(stepById(graph, "send_message_1").text).to.eq("Hello {{name}}");
		graph = updateStep(graph, "send_message_1", { text: "" });
		expect(stepById(graph, "send_message_1")).to.not.have.property("text");
		expect(visibleFields({ type: "send_message", content: "text" }, SCHEMAS)).to.not.include(
			"link"
		);
		expect(visibleFields({ type: "send_message", content: "image" }, SCHEMAS)).to.include(
			"link"
		);
		expect(visibleFields({ type: "wait", for: "reply" }, SCHEMAS)).to.not.include("hours");
		expect(visibleFields({ type: "wait", for: "time" }, SCHEMAS)).to.include("hours");
		expect(visibleFields({ type: "assign", to: "team" }, SCHEMAS)).to.include("team");
		expect(visibleFields({ type: "assign", to: "team" }, SCHEMAS)).to.not.include("user");
		expect(visibleFields({ type: "trigger", kind: "keyword" }, SCHEMAS)).to.include(
			"keywords"
		);
		expect(visibleFields({ type: "trigger", kind: "keyword" }, SCHEMAS)).to.not.include(
			"sources"
		);
	});

	it("checks a field as it is typed, in the server's own words", () => {
		const q = SCHEMAS.steps.ask.fields;
		expect(fieldProblem(q.key, "Budget")).to.contain("lower case");
		expect(fieldProblem(q.key, "budget")).to.eq("");
		expect(fieldProblem(q.question, "", "The question")).to.eq("The question is needed.");
		expect(fieldProblem(q.question, "x".repeat(1025))).to.contain("too long");
		expect(fieldProblem(SCHEMAS.steps.wait.fields.hours, 721)).to.contain("out of range");
		expect(fieldProblem(SCHEMAS.steps.wait.fields.hours, "abc")).to.contain(
			"must be a number"
		);
		expect(
			fieldProblem(SCHEMAS.steps.send_message.fields.link, "http://x.example")
		).to.contain("https");
		expect(
			fieldProblem(SCHEMAS.steps.send_message.fields.link, "https://x.example/a.png")
		).to.eq("");
		expect(fieldProblem(SCHEMAS.steps.trigger.fields.keywords, ["ok", " "])).to.contain(
			"empty or too long"
		);
	});

	it("checks what a step needs beyond one field, and lists every problem of the graph", () => {
		const step = (s) => ({ id: "s", ...s });
		expect(
			stepProblems(
				step({ type: "ask", key: "k", question: "Q?", input: "buttons" }),
				SCHEMAS
			).options
		).to.contain("needs its choices");
		expect(
			stepProblems(
				step({
					type: "ask",
					key: "k",
					question: "Q?",
					input: "list",
					options: [{ id: "a", title: "A" }],
				}),
				SCHEMAS
			).button
		).to.contain("button");
		expect(stepProblems(step({ type: "wait", for: "time" }), SCHEMAS).minutes).to.contain(
			"minutes, hours or days"
		);
		expect(stepProblems(step({ type: "assign", to: "user" }), SCHEMAS).user).to.contain(
			"needs the agent"
		);
		expect(
			stepProblems(step({ type: "send_message", content: "text" }), SCHEMAS).text
		).to.contain("needs its words");
		expect(
			stepProblems(step({ type: "trigger", kind: "keyword" }), SCHEMAS).keywords
		).to.contain("needed");
		expect(
			stepProblems(
				step({
					type: "branch",
					branches: [{ when: { field: "message.text", op: "eq", value: "a" } }],
				}),
				SCHEMAS
			).branches
		).to.contain("connect it");
		expect(stepProblems(step({ type: "end" }), SCHEMAS)).to.deep.equal({});
		const graph = addStep(emptyGraph(), "send_message", null, SCHEMAS);
		expect(graphProblems(graph, SCHEMAS).map((p) => p.step)).to.deep.equal([
			"trigger",
			"send_message_1",
		]);
	});

	it("offers only approved, switched on templates, with their language and variables", () => {
		const templates = [
			{
				name: "visit_reminder",
				language: "en",
				body: "Hi {{1}}, see you at {{2}}.",
				status: "Approved",
				enabled: 1,
			},
			{ name: "pending_one", language: "en", body: "x", status: "Pending", enabled: 1 },
			{ name: "off_one", language: "hi", body: "x", status: "Approved", enabled: 0 },
		];
		const options = templateOptions(templates);
		expect(options.map((o) => o.value)).to.deep.equal(["visit_reminder"]);
		expect(options[0]).to.include({
			label: "visit_reminder (en)",
			language: "en",
			variables: 2,
		});
		expect(templateVariables("No variables")).to.eq(0);
	});

	it("offers the lead's real fields, the flow's own answers and the person's name in the field pickers", () => {
		let graph = addStep(emptyGraph(), "ask", null, SCHEMAS);
		graph = updateStep(graph, "ask_1", { key: "budget" });
		const tokens = tokenOptions(graph, SCHEMAS).map((t) => t.value);
		expect(tokens).to.include.members([
			"{{name}}",
			"{{answer.budget}}",
			"{{lead.budget_max}}",
		]);
		const fields = conditionFieldOptions(graph, SCHEMAS).map((t) => t.value);
		expect(fields).to.include.members(["message.text", "answer.budget", "lead.stage"]);
		expect(conditionProblem({ field: "", op: "eq", value: "a" }, SCHEMAS)).to.contain("field");
		expect(conditionProblem({ field: "lead.stage", op: "eq", value: "" }, SCHEMAS)).to.contain(
			"value"
		);
		expect(conditionProblem({ field: "lead.stage", op: "empty" }, SCHEMAS)).to.eq("");
	});
});

context("SOS-WA-5: the validator's problems on the right step", () => {
	const verdict = {
		errors: [
			{
				step: "m",
				severity: "error",
				kind: "dead_end",
				text: "Leads nowhere.",
				fix: "Add an End.",
			},
			{
				step: "q",
				severity: "error",
				kind: "no_answer_field",
				text: "Unused.",
				fix: "Use it.",
			},
			{
				step: null,
				severity: "error",
				kind: "invalid",
				text: "Not well formed.",
				fix: "Fix it.",
			},
		],
		warnings: [
			{
				step: "m",
				severity: "warning",
				kind: "window",
				text: "Outside 24 hours.",
				fix: "Use a template.",
			},
		],
		notes: [],
		ok: false,
	};

	it("groups each problem under its own step, errors before warnings", () => {
		const by = issuesByStep(verdict);
		expect(Object.keys(by).sort()).to.deep.equal(["", "m", "q"]);
		expect(by.m.map((p) => p.kind)).to.deep.equal(["dead_end", "window"]);
		expect(by.q.map((p) => p.kind)).to.deep.equal(["no_answer_field"]);
		expect(by.q[0].fix).to.eq("Use it.");
	});

	it("keeps a problem with no step apart from the steps", () => {
		expect(issuesByStep(verdict)[""].map((p) => p.kind)).to.deep.equal(["invalid"]);
	});

	it("counts errors and warnings, and a missing verdict is empty", () => {
		expect(issueCounts(verdict)).to.deep.equal({ errors: 3, warnings: 1 });
		expect(issueCounts(null)).to.deep.equal({ errors: 0, warnings: 0 });
		expect(issuesByStep(null)).to.deep.equal({});
	});
});
