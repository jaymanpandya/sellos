import { apiRequest } from "../api";

// The inventory API (SOS-P4-01). Each call is one whitelisted method that checks the user's role.
const call = (method, params = {}) =>
	apiRequest({ url: `/api/method/sellos.inventory.api.${method}`, method: "POST", params });

export const inventoryApi = {
	listDevelopers: () => call("list_developers"),
	saveDeveloper: (values, name = null) => call("save_developer", { name, values }),
	listProjects: (search = "") => call("list_projects", { search }),
	getProject: (name) => call("get_project", { name }),
	saveProject: (values, name = null) => call("save_project", { name, values }),
	saveUnit: (values, name = null) => call("save_unit", { name, values }),
	listProperties: (search = "") => call("list_properties", { search }),
	saveProperty: (values, name = null) => call("save_property", { name, values }),
	setArchived: (doctype, name, archived = 1) =>
		call("set_inventory_archived", { doctype, name, archived }),
};

// The server checks every choice against the same lists.
export const UNIT_STATUSES = ["Available", "Held", "Sold"];
export const PROJECT_STATUSES = ["Upcoming", "Under construction", "Ready"];
export const UNIT_CONFIGURATIONS = ["1 RK", "1 BHK", "2 BHK", "3 BHK", "4 BHK and above"];
export const PROPERTY_TYPES = ["Apartment", "Villa", "Plot", "Office", "Shop"];

export function formatLogLine(row) {
	const when = String(row.changed_on || "").slice(0, 16);
	return row.from_status
		? `${row.from_status} to ${row.to_status} by ${row.changed_by} on ${when}`
		: `Added as ${row.to_status} by ${row.changed_by} on ${when}`;
}
