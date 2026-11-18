import { apiRequest } from "../api";

// The notification bell (SOS-P1-23). Each call is one whitelisted method that returns only the
// signed in user's own notifications.
const call = (method, params = {}) =>
	apiRequest({ url: `/api/method/sellos.crm.notifications.${method}`, method: "POST", params });

export const notificationsApi = {
	list: () => call("list_notifications"),
	markRead: (name) => call("mark_notification_read", { name }),
	markAllRead: () => call("mark_all_notifications_read"),
};
