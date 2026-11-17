import { apiRequest } from "../api";

// The users API (SOS-P1-17). Each call is one whitelisted method that only a Company Admin may call.
const call = (method, params = {}) =>
	apiRequest({ url: `/api/method/sellos.access.users.${method}`, method: "POST", params });

export const usersApi = {
	list: () => call("list_users"),
	invite: (values) => call("invite_user", values),
	resend: (email) => call("resend_invitation", { email }),
	setMobile: (email, mobile) => call("set_mobile", { email, mobile }),
	deactivate: (email) => call("deactivate_user", { email }),
	reactivate: (email) => call("reactivate_user", { email }),
	handover: (email) => call("user_handover", { email }),
};

export const ROLE_LABELS = { "SellOS Company Admin": "Company Admin", "SellOS Agent": "Agent" };
