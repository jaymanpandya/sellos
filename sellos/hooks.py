app_name = "sellos"
app_title = "SellOS"
app_publisher = "Interactive eCollective Softwares Pvt. Ltd."
app_description = "Real estate sales CRM — intelligently managed."
app_email = "jayman@theamplabs.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "sellos",
# 		"logo": "/assets/sellos/logo.png",
# 		"title": "SellOS",
# 		"route": "/sellos",
# 		"has_permission": "sellos.api.permission.has_app_permission",
# 	}
# ]

# The dock, the rail down the left of the desk, is a document rather than a hook. Author it in
# Manage Dock on a developer-mode site and press Export to App, and it is written to
# `sellos/dock/sellos/sellos.json` for git to carry. An app that ships none has no
# rail: its sidebar gets a switcher in the header instead.
#
# A companion app, one that extends a host app rather than standing on its own, says so with
# `mount_on` on that same record, and its entries are appended to the host's rail. Mounting keeps
# the companion off the apps screen, so it takes precedence over any add_to_apps_screen above.

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/sellos/css/sellos.css"
# app_include_js = "/assets/sellos/js/sellos.js"

# include js, css files in header of web template
# SOS-UI-LOGIN: every sign in page (sign in, forgot password, the two step code, a new password, an invitation, an
# expired link) in the SellOS look: one base template, one stylesheet and one brand block (sellos/sign_in.py).
web_include_css = "/assets/sellos/css/sellos_sign_in.css"
base_template = "sellos/templates/sellos_base.html"
update_website_context = ["sellos.sign_in.update_website_context"]
# web_include_js = "/assets/sellos/js/sellos.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "sellos/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_kanban_js = {"doctype" : "public/js/doctype_kanban.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "sellos/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# P0.10 every SellOS role lands in the web app after sign in
role_home_page = {
	"SellOS Platform Admin": "sellos",
	"SellOS Company Admin": "sellos",
	"SellOS Agent": "sellos",
	"SellOS Client": "sellos",
	"SellOS Channel Partner": "sellos",
	"SellOS Sales Manager": "sellos",
}

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "sellos.utils.jinja_methods",
# 	"filters": "sellos.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "sellos.install.before_install"
after_install = "sellos.access.roles.after_install"
after_migrate = [
	"sellos.access.roles.after_migrate",
	"sellos.crm.lead_sources.ensure_default_sources",
	"sellos.crm.pipeline.ensure_default_stages",
	"sellos.crm.call_outcomes.ensure_defaults",  # SOS-P1-21, after the stages it suggests
	"sellos.reports.engine.ensure_default_definitions",  # SOS-P5-01
]

# Uninstallation
# ------------

# before_uninstall = "sellos.uninstall.before_uninstall"
# after_uninstall = "sellos.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "sellos.utils.before_app_install"
# after_app_install = "sellos.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "sellos.utils.before_app_uninstall"
# after_app_uninstall = "sellos.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "sellos.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "sellos.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "sellos.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["sellos.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# P1.04 and P1.06: agents and partners see their own leads, and the records that follow a lead.
_LEAD_PERMS = "sellos.access.lead_permissions"
permission_query_conditions = {
	"Lead": f"{_LEAD_PERMS}.get_permission_query_conditions",
	"Client": f"{_LEAD_PERMS}.get_client_query_conditions",
	"Lead Activity": f"{_LEAD_PERMS}.get_child_query_conditions",
	"Lead Task": f"{_LEAD_PERMS}.get_child_query_conditions",
	"Site Visit": f"{_LEAD_PERMS}.get_child_query_conditions",
	"Consent Record": f"{_LEAD_PERMS}.get_child_query_conditions",
	"Call Log": f"{_LEAD_PERMS}.get_child_query_conditions",  # SOS-P2-05
	"WhatsApp Conversation": f"{_LEAD_PERMS}.get_child_query_conditions",  # SOS-P6-11
	"WhatsApp Message": f"{_LEAD_PERMS}.get_child_query_conditions",  # SOS-P6-11
	"Mandate": f"{_LEAD_PERMS}.get_child_query_conditions",  # SOS-P4-05
	"Record Note": "sellos.crm.notes.get_permission_query_conditions",  # SOS-LOOP
	"Sales Team": f"{_LEAD_PERMS}.get_team_query_conditions",  # SOS-P1-18
	"Channel Partner Firm": "sellos.access.partner_firms.get_permission_query_conditions",  # SOS-P7-01
	"Partner Registration": "sellos.access.partner_registrations.get_permission_query_conditions",  # SOS-P7-02
	"Shortlist": "sellos.inventory.shortlists.get_permission_query_conditions",  # SOS-P7-09
	"Commission Payout": "sellos.inventory.commissions.get_permission_query_conditions",  # SOS-P7-04
}
has_permission = {
	"Lead": f"{_LEAD_PERMS}.has_permission",
	"Client": f"{_LEAD_PERMS}.has_client_permission",
	"Lead Activity": f"{_LEAD_PERMS}.has_child_permission",
	"Lead Task": f"{_LEAD_PERMS}.has_child_permission",
	"Site Visit": f"{_LEAD_PERMS}.has_child_permission",
	"Consent Record": f"{_LEAD_PERMS}.has_child_permission",
	"Call Log": f"{_LEAD_PERMS}.has_child_permission",  # SOS-P2-05
	"WhatsApp Conversation": f"{_LEAD_PERMS}.has_child_permission",  # SOS-P6-11
	"WhatsApp Message": f"{_LEAD_PERMS}.has_child_permission",  # SOS-P6-11
	"Mandate": f"{_LEAD_PERMS}.has_child_permission",  # SOS-P4-05
	"Record Note": "sellos.crm.notes.has_permission",  # SOS-LOOP
	"Sales Team": f"{_LEAD_PERMS}.has_team_permission",  # SOS-P1-18
	"Channel Partner Firm": "sellos.access.partner_firms.has_permission",  # SOS-P7-01
	"Partner Registration": "sellos.access.partner_registrations.has_permission",  # SOS-P7-02
	"Shortlist": "sellos.inventory.shortlists.has_permission",  # SOS-P7-09
	"Commission Payout": "sellos.inventory.commissions.has_permission",  # SOS-P7-04
	# SOS-P7-01: the signed agreement. SOS-P4-05: a mandate's signed document and dossier files.
	"File": "sellos.access.file_permissions.has_file_permission",
}

# Document Events
# ---------------
# Hook on document methods and events

# SOS-WA-1: a new lead and a stage change can start a WhatsApp flow.
doc_events = {
	"Lead": {
		"after_insert": "sellos.whatsapp.flows.triggers.lead_saved",
		"on_update": "sellos.whatsapp.flows.triggers.lead_saved",
	}
}

# Scheduled Tasks
# ---------------

# P1.13 mark ended support grants as Expired. Access ends at expiry without it.
scheduler_events = {
	"all": [
		"sellos.access.support.expire_due_grants",
		"sellos.crm.notifications.notify_follow_ups",  # SOS-P1-23
		"sellos.crm.notification_preferences.send_pending",  # SOS-P7-12: emails held for quiet hours
		"sellos.inventory.holds.expire_holds",  # SOS-P7-06
		"sellos.whatsapp.flows.triggers.tick",  # SOS-WA-1: due waits, schedules and mandate expiry
	],
	"cron": {
		"*/5 * * * *": [
			"sellos.crm.response_times.check_response_times",  # SOS-P7-13
		],
		"*/15 * * * *": [
			"sellos.crm.daily_digest.send_due_digests",  # SOS-P7-14: once a day, with a catch up window
		],
	},
	"daily": [
		"sellos.intel.party_names.purge_expired",  # SOS-P3-12
		"sellos.whatsapp.groups.jobs.purge_source_text",  # SellOS prompt 6: retention of group message text
		"sellos.intel.nightly.run_scheduled",  # SOS-P3-07
		"sellos.reports.engine.refresh_all_summaries",  # SOS-P5-01
	],
	"hourly": [
		"sellos.intel.runner.run_scheduled",  # SOS-P3-01
		"sellos.whatsapp.groups.jobs.read_waiting",  # SellOS prompt 6: messages waiting for the AI model
		"sellos.scraper.alerts.mailbox.run_scheduled",  # SellOS prompt 6: portal alert emails
		"sellos.reports.exports.send_due_schedules",  # SOS-P5-04
		"sellos.crm.consent.expire_due_records",
		"sellos.provisioning.usage.collect_hourly",  # SOS-P5-03: the control site reads each company's totals
		"sellos.crm.notifications.notify_site_visits",  # SOS-P1-23
		"sellos.access.partner_registrations.expire_registrations",  # SOS-P7-02
		"sellos.inventory.mandate_expiry.send_expiry_alerts",  # SOS-P7-11
		"sellos.intel.watches.run_scheduled",  # SOS-P3-11
		"sellos.intel.legiscore.rera.run_scheduled",  # SOS-P3-16: due only when the schedule says so
		"sellos.scraper.runner.run_scheduled",  # SOS-P6-08: starts a run on the long queue when one is due
	],
}
# scheduler_events = {
# 	"all": [
# 		"sellos.tasks.all"
# 	],
# 	"daily": [
# 		"sellos.tasks.daily"
# 	],
# 	"hourly": [
# 		"sellos.tasks.hourly"
# 	],
# 	"weekly": [
# 		"sellos.tasks.weekly"
# 	],
# 	"monthly": [
# 		"sellos.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "sellos.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "sellos.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# P1.06B: the record loader leaves out the history of fields the reader may not read.
override_whitelisted_methods = {
	"frappe.desk.form.load.getdoc": "sellos.access.field_history.getdoc",
	"frappe.desk.form.load.get_docinfo": "sellos.access.field_history.get_docinfo",
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "sellos.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# P0.10 customer roles never see the desk
# P1.13 a Platform Admin with a support grant has every request logged
# P1.01 the control site opens for a Platform Admin only
before_request = [
	"sellos.mail.keep_smtp_login",  # F31
	"sellos.provisioning.control.guard_control_site",
	"sellos.access.desk_guard.block_desk",
	"sellos.access.registry.guard_api",
	"sellos.access.support.log_support_request",
]
after_request = ["sellos.access.public_listings.add_etag_header"]  # SOS-P4-08

# Job Events
# ----------
before_job = ["sellos.mail.keep_smtp_login"]  # F31
# after_job = ["sellos.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"sellos.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

website_route_rules = [
	{"from_route": "/sellos/<path:app_path>", "to_route": "sellos"},
]

page_renderer = ["sellos.spa.SellOSPage"]
