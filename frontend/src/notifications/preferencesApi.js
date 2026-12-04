import { apiRequest } from "../api";

// Notification preferences (SOS-P7-12). A person's own choices and quiet hours act on the signed in user only;
// the company's defaults are a Company Admin's.
const call = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.crm.notification_preferences.${method}`,
		method: "POST",
		params,
	});

export const preferencesApi = {
	mine: () => call("get_my_preferences"),
	saveMine: (alerts, quietFrom, quietTo) =>
		call("save_my_preferences", { alerts, quiet_from: quietFrom, quiet_to: quietTo }),
	defaults: () => call("get_company_defaults"),
	saveDefaults: (defaults) => call("save_company_defaults", { defaults }),
};

// The company default behind a person's own choice is shown in the first option of each list.
export const COMPANY_DEFAULT = "";
