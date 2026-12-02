import { apiRequest } from "../api";

// Comparables and market profiles (SOS-P3-08). Each call is one whitelisted method; the server checks the role
// and that the signed in user may read the building or project.
const call = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.intel.comparables_api.${method}`,
		method: "GET",
		params,
	});

export const marketApi = {
	// SOS-P3-09: the valuation range of a carpet area.
	valuation: (kind, name, areaSqft, saleKind = "") =>
		call("get_valuation", { kind, name, area_sqft: areaSqft, sale_kind: saleKind }),
	// SOS-P4-07: the comparables and the valuation range of a Listing or a Mandate (only `licensed: 0` when the
	// data licence switch is Off).
	attached: (doctype, name) => call("get_attached_comparables", { doctype, name }),
	profile: (kind, name) => call("get_market_profile", { kind, name }),
	comparables: (kind, name, filters = {}, start = 0, pageLength = 25) =>
		call("get_comparables", {
			kind,
			name,
			filters: JSON.stringify(filters),
			start,
			page_length: pageLength,
		}),
};
