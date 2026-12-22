import { apiRequest } from "../api";
import { formatBudget } from "../format";

// Developers, projects, units and properties (SOS-P4-01). Each call is one whitelisted method; the server
// checks the role and saves through the record's own checks.
const call = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.api.${method}`,
		method: "POST",
		params,
	});

// The Company Admin's import of developers, projects, units, properties, listings and mandates (SOS-P4-10C).
const importCall = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.import_data.${method}`,
		method: "POST",
		params,
	});

export const importApi = {
	overview: () => importCall("import_overview"),
	template: (recordType) => importCall("import_template", { record_type: recordType }),
	preview: (recordType, csvText) =>
		importCall("preview_inventory_import", { record_type: recordType, csv_text: csvText }),
	run: (recordType, csvText) =>
		importCall("run_inventory_import", { record_type: recordType, csv_text: csvText }),
};

export const inventoryApi = {
	overview: () => call("inventory_overview"),
	project: (name) => call("get_project", { name }),
	saveDeveloper: (values, name) => call("save_developer", { values, name }),
	saveProject: (values, name) => call("save_project", { values, name }),
	saveUnit: (values, name) => call("save_unit", { values, name }),
	saveProperty: (values, name) => call("save_property", { values, name }),
	setStatus: (doctype, name, status, reason = "") =>
		call("set_inventory_status", { doctype, name, status, reason }),
	setArchived: (doctype, name, archived) =>
		call("set_inventory_archived", { doctype, name, archived }),
};

// Towers, wings, floors, the units of a floor and a project's details (SOS-P7-05).
const structure = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.structure.${method}`,
		method: "POST",
		params,
	});

export const structureApi = {
	addTower: (project, tower_name, floors) =>
		structure("add_tower", { project, tower_name, floors }),
	addFloors: (tower, floors) => structure("add_floors", { tower, floors }),
	removeFloor: (tower, floor) => structure("remove_floor", { tower, floor }),
	removeTower: (tower) => structure("remove_tower", { tower }),
	generate: (values) => structure("generate_floor_units", values),
	saveDetails: (project, possession_date, amenities) =>
		structure("save_project_details", { project, possession_date, amenities }),
	saveAmenity: (amenity_name, archived = 0) =>
		structure("save_amenity", { amenity_name, archived }),
	addBrochure: (project, title, filename, content_base64) =>
		structure("add_project_brochure", { project, title, filename, content_base64 }),
	removeBrochure: (project, file) => structure("remove_project_brochure", { project, file }),
};

// The availability grid, holds and blocks (SOS-P7-06).
const holds = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.holds.${method}`,
		method: "POST",
		params,
	});

export const gridApi = {
	grid: (project, configuration = "", status = "") =>
		holds("unit_grid", { project, configuration, status }),
	hold: (unit, lead) => holds("hold_unit", { unit, lead }),
	release: (unit) => holds("release_hold", { unit }),
	block: (unit, reason) => holds("block_unit", { unit, reason }),
	unblock: (unit, reason) => holds("unblock_unit", { unit, reason }),
	saveHours: (unit_hold_hours) => holds("save_hold_settings", { unit_hold_hours }),
};

// Price lists, payment plans and the company's percentages (SOS-P7-07).
const pricing = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.pricing.${method}`,
		method: "POST",
		params,
	});

export const pricingApi = {
	project: (project) => pricing("project_pricing", { project }),
	savePriceList: (project, values) => pricing("save_price_list", { project, values }),
	savePlan: (project, values, name) => pricing("save_payment_plan", { project, values, name }),
	archivePlan: (name, archived = 1) => pricing("archive_payment_plan", { name, archived }),
	saveRates: (stamp_duty_percent, registration_percent, gst_percent) =>
		pricing("save_cost_settings", { stamp_duty_percent, registration_percent, gst_percent }),
};

// Cost sheets of a unit (SOS-P7-07).
const sheets = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.cost_sheet.${method}`,
		method: "POST",
		params,
	});

export const costSheetApi = {
	options: (unit) => sheets("cost_sheet_options", { unit }),
	make: (unit, payment_plan, optional_charges) =>
		sheets("make_cost_sheet", { unit, payment_plan, optional_charges }),
	get: (name) => sheets("get_cost_sheet", { name }),
	pdfUrl: (name) =>
		`/api/method/sellos.inventory.cost_sheet.cost_sheet_pdf?name=${encodeURIComponent(name)}`,
};

// Rupees the one way (format.js): 10155600 is "Rs 1.02 crore".
export const rupees = (n) => formatBudget(Number(n || 0));

// Listings: Primary, Direct or Partner, published only when complete (SOS-P4-02).
const listing = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.listings.${method}`,
		method: "POST",
		params,
	});

export const listingApi = {
	overview: (include_archived = 0) => listing("listing_overview", { include_archived }),
	save: (values, name) => listing("save_listing", { values, name }),
	publish: (name) => listing("publish_listing", { name }),
	unpublish: (name) => listing("unpublish_listing", { name }),
	setArchived: (name, archived) => listing("set_listing_archived", { name, archived }),
};

// Photos and videos of a listing, from the company's asset library (SOS-P4-03).
const media = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.media.${method}`,
		method: "POST",
		params,
	});

export const mediaApi = {
	get: (listing) => media("listing_media", { listing }),
	upload: (listing, title, filename, content_base64) =>
		media("upload_listing_media", { listing, title, filename, content_base64 }),
	link: (listing, media_asset) => media("link_listing_media", { listing, media_asset }),
	unlink: (listing, media_asset) => media("unlink_listing_media", { listing, media_asset }),
	reorder: (listing, order) => media("reorder_listing_media", { listing, order }),
};

// One tone per status, for the badge.
export const STATUS_TONE = {
	Available: "success",
	Held: "warning",
	Booked: "info",
	Sold: "neutral",
	Blocked: "danger",
};

// Matching buyers to units and listings, and the weights of the score (SOS-P7-08).
const matching = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.matching.${method}`,
		method: "POST",
		params,
	});

export const matchApi = {
	forLead: (lead) => matching("matches_for_lead", { lead }),
	forUnit: (unit) => matching("leads_for_unit", { unit }),
	forListing: (listing) => matching("leads_for_listing", { listing }),
	settings: () => matching("get_match_settings"),
	saveSettings: (weights) => matching("save_match_settings", weights),
};

// One tone per score: 70 and over is a good match, 40 and over a fair one.
export const scoreTone = (score) =>
	score >= 70 ? "success" : score >= 40 ? "warning" : "neutral";

// Shortlists of homes for one client, and what the client sees of them (SOS-P7-09).
const shortlists = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.shortlists.${method}`,
		method: "POST",
		params,
	});

export const shortlistApi = {
	list: (lead = "", client = "") => shortlists("list_shortlists", { lead, client }),
	get: (name) => shortlists("get_shortlist", { name }),
	create: (lead, title = "") => shortlists("create_shortlist", { lead, title }),
	update: (name, values) => shortlists("update_shortlist", { name, ...values }),
	add: (kind, target, lead = "", shortlist = "") =>
		shortlists("add_to_shortlist", { kind, target, lead, shortlist }),
	saveNote: (name, item, note) => shortlists("save_item_note", { name, item, note }),
	remove: (name, item) => shortlists("remove_shortlist_item", { name, item }),
	reorder: (name, order) => shortlists("reorder_shortlist", { name, order }),
	archive: (name, archived = 1) => shortlists("archive_shortlist", { name, archived }),
	share: (name, via) => shortlists("share_shortlist", { name, via }),
	// The client's own methods.
	mine: () => shortlists("my_shortlists"),
	mineOne: (name) => shortlists("my_shortlist", { name }),
	open: (name, item) => shortlists("open_shortlist_item", { name, item }),
};

// A server time ("2026-11-22 14:05:09.123456") as a short date and time for a person.
export function whenText(value) {
	if (!value) return "";
	const date = new Date(String(value).replace(" ", "T"));
	if (Number.isNaN(date.getTime())) return String(value);
	return date.toLocaleString("en-IN", {
		day: "numeric",
		month: "short",
		year: "numeric",
		hour: "numeric",
		minute: "2-digit",
	});
}

// Booking a unit from a lead, and cancelling the booking (SOS-P7-10).
const booking = (method, params = {}) =>
	apiRequest({
		url: `/api/method/sellos.inventory.bookings.${method}`,
		method: "POST",
		params,
	});

export const bookingApi = {
	panel: (lead, search = "", project = "") =>
		booking("booking_panel", { lead, search, project }),
	book: (lead, unit, price, booking_amount, cost_sheet = "") =>
		booking("book_unit", { lead, unit, price, booking_amount, cost_sheet }),
	cancel: (deal, reason) => booking("cancel_booking", { deal, reason }),
};

// The client's own overview (SOS-P5-05): shortlists, visits, deal status, mandate status and enquiries.
export const clientViewApi = {
	overview: () =>
		apiRequest({ url: "/api/method/sellos.crm.client_views.my_overview", method: "POST" }),
};
