import { apiRequest } from "../api";

// The flow builder's API (SOS-WA-4). Every call is one whitelisted method. A Company Admin edits; a Sales
// Manager reads. The builder saves only Drafts: publishing is another task (SOS-WA-7).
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
	create: (flowName, description) =>
		call("save_flow", { flow_name: flowName, description: description || undefined }),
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
