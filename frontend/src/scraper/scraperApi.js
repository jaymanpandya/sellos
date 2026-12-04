import { apiRequest } from "../api";

// Listing sources and the review queue of candidate listings (SOS-P6-08). Each call is one whitelisted method;
// the server checks the role. Nothing here runs the scraper: the worker does.
const call = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.scraper.api.${method}`,
		method: "POST",
		params,
	});

export const scraperApi = {
	panel: () => call("get_scraper_panel"),
	saveSettings: (values) => call("save_scraper_settings", { values }),
	saveSource: (sourceKey, values) =>
		call("save_scraper_source", { source_key: sourceKey, values }),
	candidates: (status = "New") => call("list_listing_candidates", { status }),
	approve: (name, kind) => call("approve_listing_candidate", { name, kind }),
	reject: (name) => call("reject_listing_candidate", { name }),
	saveFacebookPost: (url, text) => call("save_facebook_post", { url, text }),
};
