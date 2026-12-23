import { apiRequest } from "../api";

// Portal alert email intake, on Portal listings, Sources. A Company Admin only.
const call = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.scraper.alerts.api.${method}`,
		method: "POST",
		params,
	});

export const alertsApi = {
	get: () => call("get_alert_intake"),
	save: (values) => call("save_alert_intake", { values }),
	test: () => call("check_alert_connection"),
	checkNow: () => call("check_alerts_now"),
};
