import { apiRequest } from "../api";

// The flow builder's API (SOS-WA-4). Every call is one whitelisted method. A Company Admin edits; a Sales
// Manager reads. The builder saves Drafts; versions, publish, roll back, the kill switch and the run log are SOS-WA-7's.
const call = (method, params = {}) =>
	apiRequest({ url: `/api/method/sellos.whatsapp.flows.api.${method}`, method: "POST", params });
const other = (method, params = {}) =>
	apiRequest({ url: `/api/method/${method}`, method: "POST", params });

export const flowsApi = {
	list: () => call("list_flows"),
	get: (flow, version) => call("get_flow", { flow, version }),
	schemas: () => call("flow_step_schemas"),
	// The server's verdict on the canvas as it is now, saved or not (SOS-WA-5).
	validate: (graph) => call("validate_flow", { graph: JSON.stringify(graph) }),
	validateVersion: (flow, version) => call("validate_flow", { flow, version }),
	create: (flowName, description) =>
		call("save_flow", { flow_name: flowName, description: description || undefined }),
	// The starter workflows (SOS-WA-8): the gallery, and a copy of one as the company's own Drafts.
	starters: () => other("sellos.whatsapp.starters.list_starter_workflows"),
	useStarter: (starter) => other("sellos.whatsapp.starters.use_starter_workflow", { starter }),
	// The test panel (SOS-WA-6): what a person may choose, and one run of the pretend conversation. The whole
	// conversation (`events`) is sent each time; nothing is sent to a customer and no lead is written.
	testOptions: () => call("flow_test_options"),
	runTest: (flow, version, events, options, testRun) =>
		call("run_flow_test", {
			flow,
			version: version || undefined,
			events: JSON.stringify(events),
			options: JSON.stringify(options),
			test_run: testRun || undefined,
		}),
	// Versions and the run log (SOS-WA-7). Only a Company Admin calls these; the server decides.
	publish: (flow, version) => call("publish_flow", { flow, version }),
	rollBack: (flow, version) => call("roll_back_flow", { flow, version }),
	setKillSwitch: (flow, on) => call("set_flow_kill_switch", { flow, on: on ? 1 : 0 }),
	runs: (filters = {}) => call("list_flow_runs", filters),
	run: (run) => call("get_flow_run", { run }),
	saveDraft: (flow, graph, version) =>
		call("save_flow_draft", {
			flow,
			graph: JSON.stringify(graph),
			version: version || undefined,
		}),
};

// The real lists the pickers offer.
export const pickerApi = {
	templates: () => other("sellos.whatsapp.settings.list_whatsapp_templates"),
	stages: (pipeline) => other("sellos.crm.api.list_stages", { pipeline_name: pipeline }),
	sources: () => other("sellos.crm.api.list_lead_sources"),
	teams: () => other("sellos.access.teams.list_teams"),
	users: () => other("sellos.access.users.list_users"),
};
