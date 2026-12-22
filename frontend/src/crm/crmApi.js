import { apiRequest } from "../api";

// The CRM API (P1.06). Each call is one whitelisted method that checks the user's role. The request
// helper returns the method's own return value, not the {message: ...} wrapper (SOS-P1-06A).
const call = (method, params = {}) =>
	apiRequest({ url: `/api/method/sellos.crm.api.${method}`, method: "POST", params });

const callForms = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.crm.campaign_forms.${method}`,
		method: "POST",
		params,
	});

// SOS-P2-08: the Company Admin's Enquiry page link and key.
export const enquiryPageApi = {
	get: () =>
		apiRequest({ url: "/api/method/sellos.crm.enquiry.get_enquiry_settings", method: "POST" }),
	rotate: () =>
		apiRequest({ url: "/api/method/sellos.crm.enquiry.rotate_enquiry_key", method: "POST" }),
};

// SOS-P4-11: the Company Admin's campaign forms. The Lead intake key is shown once, when it is made.
export const campaignFormsApi = {
	list: (includeArchived = 0) =>
		callForms("list_campaign_forms", { include_archived: includeArchived }),
	save: (values, name = null) => callForms("save_campaign_form", { name, values }),
	archive: (name) => callForms("archive_campaign_form", { name }),
	restore: (name) => callForms("restore_campaign_form", { name }),
	snippets: (name, key = null) => callForms("campaign_form_snippets", { name, key }),
	rotateKey: () => callForms("rotate_campaign_key"),
};

// SOS-LOOP: what is new, for the Company Admin.
export const whatsNewApi = {
	list: () =>
		apiRequest({ url: "/api/method/sellos.crm.whats_new.list_whats_new", method: "POST" }),
};

export const crmApi = {
	listLeads: (search = "", includeArchived = 0, filters = {}) =>
		call("list_leads", { search, include_archived: includeArchived, ...filters }),
	// The pipeline board and its filter boxes (SOS-P1-24). The board takes the list's filters.
	getBoard: (search = "", filters = {}) => call("get_board", { search, ...filters }),
	leadFilterOptions: () => call("lead_filter_options"),
	// SOS-P1-19: the agents a Company Admin or Sales Manager may give leads to, and a bulk move.
	reassignOptions: () => call("reassign_options"),
	listAssignmentRules: () => call("list_assignment_rules"),
	saveAssignmentRule: (values, name = null) => call("save_assignment_rule", { name, values }),
	deleteAssignmentRule: (name) => call("delete_assignment_rule", { name }),
	setDefaultTeam: (team) => call("set_default_team", { team }),
	bulkReassign: (assignedTo, leads) =>
		call("bulk_reassign_leads", { assigned_to: assignedTo, leads }),
	// SOS-P1-12: the bought list import. The preview writes nothing.
	previewLeadImport: (csvText, mapping = null) =>
		call("preview_lead_import", { csv_text: csvText, mapping }),
	importBoughtList: (csvText, mapping, listName) =>
		call("import_bought_list", { csv_text: csvText, mapping, list_name: listName }),
	getLead: (name) => call("get_lead", { name }),
	findDuplicates: (values) => call("find_duplicates", values),
	mergeClients: (keep, merge) => call("merge_clients", { keep, merge }),
	listClients: (search = "") => call("list_clients", { search }),
	saveClient: (values, name = null) => call("save_client", { name, values }),
	listLeadSources: (includeDisabled = 0) =>
		call("list_lead_sources", { include_disabled: includeDisabled }),
	saveLeadSource: (values, name = null) => call("save_lead_source", { name, values }),
	listStages: (pipeline = "Buyer") => call("list_stages", { pipeline_name: pipeline }),
	moveLeadStage: (lead, stage, lostReason = null) =>
		call("move_lead_stage", { lead, stage, lost_reason: lostReason }),
	// The call outcome and lost reason lists a Company Admin edits (SOS-P1-21).
	listCallOutcomes: (includeDisabled = 0) =>
		call("list_call_outcomes", { include_disabled: includeDisabled }),
	saveCallOutcome: (values, name = null) => call("save_call_outcome", { name, values }),
	deleteCallOutcome: (name) => call("delete_call_outcome", { name }),
	listLostReasons: (includeDisabled = 0) =>
		call("list_lost_reasons", { include_disabled: includeDisabled }),
	saveLostReason: (values, name = null) => call("save_lost_reason", { name, values }),
	deleteLostReason: (name) => call("delete_lost_reason", { name }),
	// A call logged by hand: outcome, notes, duration and the follow up the outcome needs.
	logCall: (lead, values) => call("log_call", { lead, ...values }),
	saveLead: (values, name = null) => call("save_lead", { name, values }),
	addActivity: (lead, activityType, notes = "") =>
		call("add_activity", { lead, activity_type: activityType, notes }),
	saveTask: (values, name = null) => call("save_task", { name, values }),
	// Follow ups (SOS-P1-22). Marking one done needs the call outcome or a note.
	completeFollowUp: (name, values) => call("complete_follow_up", { name, ...values }),
	listFollowUps: (status = "Open", everyone = 0) =>
		call("list_follow_ups", { status, everyone }),
	getFollowUpSettings: () => call("get_follow_up_settings"),
	saveFollowUpSettings: (untouchedDays) =>
		call("save_follow_up_settings", { untouched_days: untouchedDays }),
	// The Today screen (SOS-P1-26): four lists and their counts, by agent for a Sales Manager.
	todayScreen: () => call("today_screen"),
	// The caller queue (SOS-P2-09): every lead the user may see, Consented first by soonest expiry.
	callerQueue: () => call("caller_queue"),
	// Site visits (SOS-P1-25): book, the calendar, tomorrow's confirmations, confirm and mark done.
	saveSiteVisit: (values, name = null) => call("save_site_visit", { name, values }),
	siteVisitOptions: () => call("site_visit_options"),
	siteVisitCalendar: (view = "week", date = null) => call("site_visit_calendar", { view, date }),
	tomorrowsSiteVisits: () => call("tomorrows_site_visits"),
	confirmSiteVisit: (name, confirmationStatus, visitDatetime = null) =>
		call("confirm_site_visit", {
			name,
			confirmation_status: confirmationStatus,
			visit_datetime: visitDatetime,
		}),
	completeSiteVisit: (name, outcome, outcomeNotes = "") =>
		call("complete_site_visit", { name, outcome, outcome_notes: outcomeNotes }),
	recordConsent: (lead, basis, evidenceLink) =>
		call("record_consent", { lead, basis, evidence_link: evidenceLink }),
	recordOptOut: (lead, source) => call("record_opt_out", { lead, source }),
	recordDndResult: (lead, registered = 1) => call("record_dnd_result", { lead, registered }),
	setArchived: (doctype, name, archived = 1) =>
		call("set_archived", { doctype, name, archived }),
};

export const CLIENT_TYPES = ["Buyer", "Seller", "Investor", "NRI"];
export const CONSENT_BASES = ["Consent", "Inquiry", "Application"];
export const STOP_SOURCES = [
	"Phone call",
	"WhatsApp",
	"SMS",
	"Email",
	"In person",
	"Website",
	"Other",
];
// What a buyer wants (SOS-P1-15). The server checks every choice against the same lists.
export const CONFIGURATIONS = ["1 RK", "1 BHK", "2 BHK", "3 BHK", "4 BHK and above"];
export const PROPERTY_TYPES = ["Apartment", "Villa", "Plot", "Office", "Shop"];
export const PURPOSES = ["End use", "Investment"];
export const TIMELINES = ["Immediate", "Within 3 months", "3 to 6 months", "Over 6 months"];
export const POSSESSIONS = ["Ready", "Under construction", "Any"];
export const ACTIVITY_TYPES = ["Call", "WhatsApp", "Email", "Meeting", "Note"];

// The message the server sent for a failed call, or the fallback. The request helper puts the
// server's messages in error.messages as plain text. The product framework name is never shown.
export function serverMessage(error, fallback) {
	const messages = (error?.messages || []).map((m) =>
		String(m)
			.replace(/<[^>]*>/g, "")
			.trim()
	);
	const text = messages.find((m) => m && m !== "Internal Server Error" && !/frappe/i.test(m));
	if (text) return text;
	// Some failures carry the reason in the answer body instead of in the parsed messages.
	const body = error?.response?.data;
	for (const raw of [body?._server_messages, body?.message]) {
		try {
			const list = typeof raw === "string" && raw.startsWith("[") ? JSON.parse(raw) : [];
			const first = list.map((x) =>
				typeof x === "string" ? JSON.parse(x).message : x?.message
			)[0];
			const clean = String(first || "")
				.replace(/<[^>]*>/g, "")
				.trim();
			if (clean) return clean;
		} catch {
			// not a message list
		}
	}
	if (error?.response?.status === 403) return "You do not have permission to do this.";
	return fallback;
}
