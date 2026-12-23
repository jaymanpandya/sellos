"""Show the fixture WhatsApp export on a demo company: the group "ZZ Test Group" (fake numbers only).

	bench --site sellos_tenant_demobom.localhost execute sellos.testing.whatsapp_demo.seed

Runs only on a demo site, as a Company Admin who is already there. It creates no user, sets no password and
sends nothing. Running it again changes nothing.
"""

import base64
import os

import frappe

from sellos.access.roles import COMPANY_ADMIN
from sellos.testing.demo import check_demo_site

EXPORT = "WhatsApp Chat with ZZ Test Group.txt"
OWNER_PATTERN = "jayman.pandya+%"


def _company_admin() -> str:
	for user in frappe.get_all(
		"User", filters={"name": ["like", OWNER_PATTERN], "enabled": 1}, pluck="name", order_by="name asc"
	):
		if COMPANY_ADMIN in frappe.get_roles(user):
			return user
	frappe.throw("No existing Company Admin with a jayman.pandya+ address on this site.")


def seed():
	check_demo_site()
	from sellos.whatsapp.groups import api

	# joined by hand: get_app_path would rewrite the file name's spaces and capitals
	path = os.path.join(frappe.get_app_path("sellos"), "tests", "fixtures", "whatsapp", EXPORT)
	with open(path, "rb") as source:
		content = base64.b64encode(source.read()).decode()
	previous = frappe.session.user
	frappe.set_user(_company_admin())
	try:
		done = api.upload_whatsapp_exports([{"filename": EXPORT, "content_base64": content}])
	finally:
		frappe.set_user(previous)
	frappe.db.commit()
	print(done)
	return done
