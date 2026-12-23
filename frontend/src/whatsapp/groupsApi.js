import { apiRequest } from "../api";

// WhatsApp group import and the contacts it found. Each call is one whitelisted method for a Company Admin.
const call = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.whatsapp.groups.api.${method}`,
		method: "POST",
		params,
	});

export const groupsApi = {
	overview: () => call("get_whatsapp_groups"),
	upload: (files) => call("upload_whatsapp_exports", { files }),
	saveGroup: (name, values) => call("save_whatsapp_group", { name, ...values }),
	createKey: () => call("create_whatsapp_intake_key"),
	saveSettings: (values) => call("save_whatsapp_import_settings", values),
	readWaiting: () => call("read_waiting_messages"),
	removeRequirement: (name) => call("remove_whatsapp_requirement", { name }),
	contacts: () => call("list_whatsapp_partners"),
	verify: (names) => call("verify_whatsapp_partners", { names }),
	remove: (names) => call("remove_whatsapp_partners", { names }),
};
