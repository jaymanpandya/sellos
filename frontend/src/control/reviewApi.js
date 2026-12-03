import { apiRequest } from "../api";

// SOS-P3-17: the review queue's methods (Platform Admin only, control site). A figure is changed only by these.
const call = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.intel.legiscore.figures_api.${method}`,
		method: "POST",
		params,
	});

export const reviewApi = {
	queue: (status = "Pending") => call("get_review_queue", { status }),
	log: (figure) => call("get_figure_log", { figure }),
	approve: (figure) => call("approve_figure", { figure }),
	correct: (figure, values) =>
		call("correct_figure", { figure, values: JSON.stringify(values) }),
	reject: (figure, reason) => call("reject_figure", { figure, reason }),
	buildings: () => call("get_building_figures"),
	projects: () => call("get_project_figures"),
};
