// SOS-AGENT-1: the method each page loads its data with. The router refuses the page to a role the
// permission matrix (sellos/access/matrix.py) refuses that method, so a page and its methods cannot
// disagree: an Agent who may not read deals is shown the No access page, never the Deals frame with a
// refusal line under it. A page with no restricted method of its own lists none (`[]`); its area (see
// personas.js) decides. Every route in router.js is listed here, and the test
// sellos/access/test_route_access.py fails the build when one is missing or names a method the matrix
// does not know. `routeAccess.js` holds the matrix's answer for these methods and is generated from it
// (`bench --site SITE execute sellos.access.route_access.write`), and the same test fails when it is stale.
export const ROUTE_GATES = {
	home: [],
	gallery: [],
	leads: ["sellos.crm.api.list_leads"],
	sellers: ["sellos.crm.api.list_leads"],
	seller: ["sellos.crm.api.get_lead"],
	mandates: ["sellos.inventory.mandates.mandate_overview"],
	"mandates-ending": ["sellos.inventory.mandates.mandates_ending"],
	mandate: ["sellos.inventory.mandates.mandate_overview"],
	deals: ["sellos.inventory.deals.deal_overview"],
	deal: ["sellos.inventory.deals.get_deal"],
	commission: ["sellos.inventory.commissions.commission_overview"],
	lead: ["sellos.crm.api.get_lead"],
	"import-leads": ["sellos.crm.api.preview_lead_import"],
	"call-queue": ["sellos.crm.api.caller_queue"],
	"site-visits": ["sellos.crm.api.site_visit_calendar"],
	"partner-leads": ["sellos.crm.api.list_leads"],
	"partner-lead": ["sellos.crm.api.get_lead"],
	"support-access": ["sellos.access.support.list_support_grants"],
	users: ["sellos.access.users.list_users"],
	"notification-settings": ["sellos.crm.notification_preferences.get_my_preferences"],
	"company-settings": ["sellos.crm.notes.note_type_settings"],
	integrations: ["sellos.config.integrations.list_integrations"],
	"company-profile": ["sellos.inventory.branding.get_company_profile"],
	telephony: ["sellos.telephony.settings.get_telephony_settings"],
	"whatsapp-setup": ["sellos.whatsapp.settings.get_whatsapp_settings"],
	flows: ["sellos.whatsapp.flows.api.list_flows"],
	"flow-runs": ["sellos.whatsapp.flows.api.list_flow_runs"],
	"flow-starters": ["sellos.whatsapp.starters.list_starter_workflows"],
	flow: ["sellos.whatsapp.flows.api.get_flow"],
	whatsapp: ["sellos.whatsapp.conversations.list_whatsapp_conversations"],
	"response-alerts": ["sellos.crm.response_times.get_response_limits"],
	"call-lists": ["sellos.crm.api.list_call_outcomes"],
	teams: ["sellos.access.teams.list_teams"],
	inventory: ["sellos.inventory.api.inventory_overview"],
	"import-inventory": ["sellos.inventory.import_data.import_overview"],
	buildings: ["sellos.intel.buildings_api.list_buildings"],
	"portal-listings": ["sellos.scraper.api.list_listing_candidates"],
	"facebook-capture": ["sellos.scraper.api.save_facebook_post"],
	"whatsapp-groups": ["sellos.whatsapp.groups.api.get_whatsapp_groups"],
	listings: ["sellos.inventory.listings.listing_overview"],
	"building-market": ["sellos.intel.comparables_api.get_market_profile"],
	assistant: ["sellos.intel.assistant.ask_assistant"],
	"project-market": ["sellos.intel.comparables_api.get_market_profile"],
	project: ["sellos.inventory.api.get_project"],
	"cost-sheet": ["sellos.inventory.cost_sheet.get_cost_sheet"],
	"partner-firms": ["sellos.access.partner_firms.list_partner_firms"],
	"partner-registrations": ["sellos.access.partner_registrations.list_partner_registrations"],
	"partner-shares": ["sellos.inventory.partner_shares.partner_share_options"],
	"partner-shared": ["sellos.inventory.partner_shares.my_shared_projects"],
	"partner-register": ["sellos.access.partner_registrations.partner_registration_form"],
	"partner-firm": ["sellos.access.partner_firms.my_partner_firm"],
	"whats-new": [],
	"campaign-forms": ["sellos.crm.campaign_forms.list_campaign_forms"],
	"assignment-rules": ["sellos.crm.api.list_assignment_rules"],
	"team-report": ["sellos.reports.team.team_report"],
	reports: ["sellos.reports.engine.list_reports"],
	"business-reports": ["sellos.reports.standard.lead_funnel"],
	"call-reports": ["sellos.reports.calls.call_report"],
	"setup-wizard": ["sellos.config.setup_wizard.get_setup_state"],
	tenants: [],
	"platform-reports": ["sellos.reports.platform.list_platform_reports"],
	"market-data": ["sellos.intel.legiscore.api.get_market_data_panel"],
	"market-data-review": ["sellos.intel.match_api.list_match_review"],
	"partner-reports": ["sellos.reports.partner.partner_report"],
	"partner-earnings": ["sellos.crm.partner_views.partner_overview"],
	"partner-commission": ["sellos.inventory.commissions.partner_commission"],
	"client-overview": ["sellos.crm.client_views.my_overview"],
	"client-shortlists": ["sellos.inventory.shortlists.my_shortlists"],
	"client-shortlist": ["sellos.inventory.shortlists.my_shortlist"],
	"no-access": [],
	"not-found": [],
};

// The partner pages whose methods refuse a partner unless their firm is Approved (sellos/access/partner_registrations.py
// `_approved_partner`, sellos/inventory/partner_shares.py `_approved_firm`). Unlike the other partner pages, a login with
// no firm at all is refused here too, so the router does not let it in (it would show the frame and a refusal).
export const APPROVED_FIRM_ROUTES = new Set(["partner-register", "partner-shared"]);

// Does a user holding these roles pass the gate? Every method of the gate must allow one of the roles. A
// method the matrix does not list is refused, so a mistyped gate fails closed.
export function gateAllows(methodRoles, gate, roles) {
	return gate.every((method) =>
		(methodRoles[method] || []).some((role) => roles.includes(role))
	);
}
