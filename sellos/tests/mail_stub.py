"""A stand in for what `frappe.sendmail` returns, for tests that replace it (SOS-INT-3).

`sellos.mail.send_mail` sends at once and then reads the Email Queue row, so a test that replaces `frappe.sendmail`
returns a queue whose row is already Sent. Call it inside the test's own transaction.
"""

from types import SimpleNamespace

import frappe


def sent_queue(status="Sent", error=""):
	doc = frappe.get_doc(
		{
			"doctype": "Email Queue",
			"sender": "stub@example.com",
			"message": "Subject: stub\n\nbody",
			"status": status,
			"error": error,
			"recipients": [{"recipient": "stub@example.com", "status": "Not Sent"}],
		}
	).insert(ignore_permissions=True)
	return SimpleNamespace(name=doc.name, send=lambda: None)
