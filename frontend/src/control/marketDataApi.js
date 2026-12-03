import { apiRequest } from "../api";

// SOS-P3-14: the Market data source panel's methods (Platform Admin only, control site). None returns the key.
const call = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.intel.legiscore.api.${method}`,
		method: "POST",
		params,
	});

export const marketDataApi = {
	panel: () => call("get_market_data_panel"),
	save: (values) => call("save_market_data_settings", values),
	refresh: () => call("refresh_market_credits"),
	lookup: (kind, name, parent) => call("lookup_market_place", { kind, name, parent }),
	estimate: (searches) => call("estimate_market_run", { searches: JSON.stringify(searches) }),
	index2: () => call("list_index2_searches"),
	// SOS-P3-16: the RERA checks and each project's dated snapshots (the schedule is saved with `save`).
	rera: () => call("list_rera_checks"),
	snapshots: (project) => call("list_project_snapshots", { project }),
	run: (searches, confirmed_credits) =>
		call("start_market_run", { searches: JSON.stringify(searches), confirmed_credits }),
};
