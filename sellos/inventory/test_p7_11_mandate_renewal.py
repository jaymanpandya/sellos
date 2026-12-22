"""SOS-P7-11: a mandate's end date and its status worked out from it, the list of mandates ending, the alerts
30, 15 and 7 days before the end, and renewal that keeps the history."""

from pathlib import Path
from unittest import mock

import frappe
from frappe.utils import add_days, getdate

from sellos.access.matrix import MATRIX
from sellos.access.roles import AGENT, COMPANY_ADMIN
from sellos.crm.test_crm import as_user, email
from sellos.inventory import mandate_expiry, mandates
from sellos.inventory.test_p4_05_mandate import PDF, MandateCase, b64
from sellos.sellos.doctype.mandate.mandate import expiry_status

START = "2027-01-01"
END = getdate("2027-07-01")  # START and 6 months
NEW_END = "2028-01-01"


def p711_files():
	return set(Path(frappe.get_site_path("private", "files")).glob("p711_*"))


class TestMandateExpiryStatus(MandateCase):
	"""SOS-P7-11: Active, Expiring (30 days or fewer before the end, the end date included) or Expired."""

	def test_the_status_at_each_boundary_with_a_fixed_clock(self):
		for days, expected in (
			(-100, "Active"),
			(-31, "Active"),
			(-30, "Expiring"),
			(-1, "Expiring"),
			(0, "Expiring"),
			(1, "Expired"),
			(400, "Expired"),
		):
			self.assertEqual(expiry_status(END, add_days(END, days)), expected, days)
		self.assertIsNone(expiry_status(None))

	def test_a_mandate_has_an_end_date_worked_out_from_its_start_and_term(self):
		name = self.mandate(self.agent_seller(), start_date=START)
		doc = frappe.get_doc("Mandate", name)
		self.assertEqual(doc.end_date, END)
		self.assertEqual(self.row(name)["ends_on"], str(END))
		self.assertIn(self.row(name)["expiry_status"], ("Active", "Expiring", "Expired"))

	def test_a_draft_follows_its_terms_but_a_signed_end_date_moves_only_by_renewal(self):
		name = self.mandate(self.agent_seller(), start_date=START)
		self.mandate_edit(name, term_months=12)
		self.assertEqual(frappe.get_doc("Mandate", name).end_date, getdate("2028-01-01"))
		self.mandate_edit(name, term_months=6)
		self.sign(name)
		doc = frappe.get_doc("Mandate", name)
		doc.end_date = NEW_END
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		self.assertEqual(frappe.get_doc("Mandate", name).end_date, END)

	def mandate_edit(self, name, **values):
		as_user("agent")
		mandates.save_mandate(values, name=name)


class TestMandatesEnding(MandateCase):
	"""SOS-P7-11: the list of mandates ending in the next 30 days and those expired, filterable by agent."""

	def signed(self, lead, start=START):
		name = self.mandate(lead, start_date=start)
		self.sign(name)
		return name

	def test_only_expiring_and_expired_signed_mandates_are_listed_and_filter_by_agent(self):
		signed = self.signed(self.agent_seller("A"))
		draft = self.mandate(self.agent_seller("B"), start_date=START)
		archived = self.signed(self.agent_seller("C"))
		as_user("company_admin")
		mandates.set_mandate_archived(archived)
		as_user("agent")

		def names(on, agent=None):
			return [m["name"] for m in mandates.ending_overview(agent, on)["mandates"]]

		self.assertEqual(names(add_days(END, -31)), [])
		self.assertEqual(names(add_days(END, -30)), [signed])
		self.assertEqual(names(END), [signed])
		self.assertEqual(names(add_days(END, 1)), [signed])
		self.assertNotIn(draft, names(END))
		self.assertNotIn(archived, names(END))
		row = mandates.ending_overview(None, add_days(END, 1))["mandates"][0]
		self.assertEqual((row["expiry_status"], row["days_left"]), ("Expired", -1))
		self.assertEqual(names(END, email("agent")), [signed])
		self.assertEqual(names(END, "nobody@example.com"), [])
		self.assertEqual(
			mandates.ending_overview(None, END)["agents"],
			[{"value": email("agent"), "label": frappe.db.get_value("User", email("agent"), "full_name")}],
		)

	def test_the_list_method_is_declared_for_the_company_admin_and_the_agent_only(self):
		for method in ("mandates_ending", "renew_mandate"):
			self.assertEqual(MATRIX[f"sellos.inventory.mandates.{method}"], frozenset({COMPANY_ADMIN, AGENT}))
		as_user("client")
		with self.assertRaises(frappe.PermissionError):
			mandates.mandates_ending()


class TestMandateExpiryAlerts(MandateCase):
	"""SOS-P7-11: the agent and the Company Admin are told 30, 15 and 7 days before the end, once each."""

	def setUp(self):
		super().setUp()
		self.name = self.mandate(self.agent_seller(), start_date=START)
		self.sign(self.name)
		self.agent, self.admin = email("agent"), email("company_admin")
		# The test site has no outgoing email account, so the mail is captured where it is handed over.
		patcher = mock.patch("sellos.inventory.mandate_expiry.frappe.sendmail")
		self.sendmail = patcher.start()
		self.addCleanup(patcher.stop)

	def told(self, user=None):
		filters = {"event": "Mandate ending", "dedupe_key": ["like", f"%{self.name}:%"]}
		if user:
			filters["recipient"] = user
		return frappe.get_all("App Notification", filters=filters, pluck="title")

	def emailed(self, user):
		return [c.kwargs for c in self.sendmail.call_args_list if c.kwargs["recipients"] == [user]]

	def test_alerts_go_out_on_the_right_days_only_and_once_each(self):
		for days in (31, 29, 16, 14, 8, 6, 0):
			mandate_expiry.send_expiry_alerts(add_days(END, -days))
		self.assertEqual(self.told(), [], "no alert on any other day")
		for days in (30, 15, 7):
			first = mandate_expiry.send_expiry_alerts(add_days(END, -days))
			self.assertGreaterEqual(first["notified"], 2)
			self.assertEqual(mandate_expiry.send_expiry_alerts(add_days(END, -days)), {"notified": 0})
		for user in (self.agent, self.admin):
			self.assertEqual(
				sorted(self.told(user)),
				sorted(f"Mandate ends in {d} days" for d in (30, 15, 7)),
			)

	def test_the_alert_is_also_sent_by_email_to_the_agent_and_the_company_admin_once(self):
		mandate_expiry.send_expiry_alerts(add_days(END, -30))
		mandate_expiry.send_expiry_alerts(add_days(END, -30))
		for user in (self.agent, self.admin):
			sent = self.emailed(user)
			self.assertEqual(len(sent), 1, user)
			self.assertEqual(sent[0]["subject"], "Mandate ends in 30 days")
			self.assertIn("1 Jul 2027", sent[0]["message"])
		everyone = {c.kwargs["recipients"][0] for c in self.sendmail.call_args_list}
		self.assertTrue(everyone <= {self.agent, *mandate_expiry._recipients(self.agent)}, everyone)

	def test_the_seller_is_not_messaged_and_a_draft_or_archived_mandate_is_not_alerted(self):
		draft = self.mandate(self.agent_seller("D"), start_date=START)
		as_user("company_admin")
		mandates.set_mandate_archived(self.name)
		mandate_expiry.send_expiry_alerts(add_days(END, -30))
		self.assertFalse(frappe.get_all("App Notification", filters={"dedupe_key": ["like", f"%{draft}:%"]}))
		self.assertEqual(self.told(), [])

	def test_a_renewal_starts_the_countdown_again(self):
		mandate_expiry.send_expiry_alerts(add_days(END, -30))
		as_user("agent")
		mandates.renew_mandate(self.name, NEW_END, "p711_renewal.pdf", b64(PDF + b"% alerts"))
		renewed = getdate(NEW_END)
		self.assertEqual(mandate_expiry.send_expiry_alerts(add_days(END, -30)), {"notified": 0})
		self.assertGreaterEqual(mandate_expiry.send_expiry_alerts(add_days(renewed, -30))["notified"], 2)


class TestMandateRenewal(MandateCase):
	"""SOS-P7-11: renewing records a new end date and the new signed document, and keeps the earlier ones."""

	def setUp(self):
		super().setUp()
		self.name = self.mandate(self.agent_seller(), start_date=START)
		self.sign(self.name)
		before = p711_files()
		self.addCleanup(lambda: [p.unlink() for p in p711_files() - before])

	def renew(self, end, filename="p711_renewal.pdf", content=None, who="agent"):
		as_user(who)
		content = PDF + f"% {filename} {end}".encode() if content is None else content
		return mandates.renew_mandate(self.name, end, filename, b64(content))

	def test_renewing_moves_the_end_date_and_keeps_the_terms_and_documents(self):
		first_document = frappe.get_doc("Mandate", self.name).signed_document
		self.renew("2027-12-31", "p711_one.pdf")
		self.renew(NEW_END, "p711_two.pdf")
		doc = frappe.get_doc("Mandate", self.name)
		self.assertEqual(doc.end_date, getdate(NEW_END))
		self.assertEqual((doc.term_months, doc.fee_percent, doc.start_date), (6, 1.5, getdate(START)))
		self.assertEqual(doc.signed_document, first_document)
		self.assertEqual(
			[(r.previous_end_date, r.new_end_date) for r in doc.renewals],
			[(END, getdate("2027-12-31")), (getdate("2027-12-31"), getdate(NEW_END))],
		)
		self.assertTrue(all(r.signed_document and r.renewed_by == email("agent") for r in doc.renewals))
		self.assertEqual(len({r.signed_document for r in doc.renewals} | {first_document}), 3)
		row = self.row(self.name)
		self.assertEqual(row["ends_on"], NEW_END)
		self.assertEqual(len(row["renewals"]), 2)
		self.assertEqual(row["signed_document"], first_document)

	def test_the_history_can_not_be_changed_or_removed(self):
		self.renew(NEW_END)
		doc = frappe.get_doc("Mandate", self.name)
		doc.renewals[0].new_end_date = "2030-01-01"
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		doc = frappe.get_doc("Mandate", self.name)
		doc.renewals = []
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		self.assertEqual(len(frappe.get_doc("Mandate", self.name).renewals), 1)

	def test_a_renewal_needs_a_later_date_and_a_valid_signed_document(self):
		for end in ("2027-07-01", "2027-06-30"):
			with self.assertRaises(frappe.ValidationError):
				self.renew(end)
		with self.assertRaises(frappe.ValidationError):
			self.renew(NEW_END, "p711_bad.pdf", b"<html>not a pdf</html>")
		with self.assertRaises(frappe.ValidationError):
			self.renew(NEW_END, "p711_empty.pdf", b"")
		doc = frappe.get_doc("Mandate", self.name)
		self.assertEqual((doc.end_date, len(doc.renewals)), (END, 0))

	def test_each_refusal_says_its_real_reason_and_a_small_valid_pdf_is_accepted(self):
		"""F30: the reason is the file's or the date's own, never a general failure."""
		cases = (
			(("2027-07-01", "p711_a.pdf", None), "after the current one"),
			((NEW_END, "p711_b.txt", b"hello"), "must be a PDF, PNG or JPG"),
			((NEW_END, "p711_c.pdf", b""), "file is empty"),
			((NEW_END, "p711_d.pdf", b"<html>x</html>"), "not a valid PDF"),
			((NEW_END, "p711_e.pdf", PDF + b"x" * (5 * 1024 * 1024)), "up to 5 MB"),
		)
		for (end, filename, content), reason in cases:
			with self.subTest(reason=reason), self.assertRaises(frappe.ValidationError) as caught:
				self.renew(end, filename, content)
			self.assertIn(reason, str(caught.exception))
		self.renew(NEW_END, "p711_small.pdf", PDF)
		self.assertEqual(frappe.get_doc("Mandate", self.name).end_date, getdate(NEW_END))

	def test_a_45_byte_file_called_zz_test_pdf_is_told_what_is_wrong_with_it(self):
		"""F30: the failure was a vague "The mandate could not be renewed." for a 45 byte file."""
		not_a_pdf = b"zz test file, not a real pdf, 45 bytes long.."
		self.assertEqual(len(not_a_pdf), 45)
		with self.assertRaises(frappe.ValidationError) as caught:
			self.renew(NEW_END, "zz_test.pdf", not_a_pdf)
		self.assertIn(
			"This file is not a valid PDF, PNG or JPG file. Choose the signed document again.",
			str(caught.exception),
		)
		# The real failure: it begins with %PDF but is not a readable PDF. It reached Frappe's File insert,
		# which raised a bare PdfReadError, and the screen could only say "could not be renewed".
		damaged = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
		self.assertEqual(len(damaged), 45)
		with self.assertRaises(frappe.ValidationError) as caught:
			self.renew(NEW_END, "zz_test.pdf", damaged)
		self.assertIn("This PDF is damaged or incomplete and cannot be read.", str(caught.exception))
		self.assertEqual(frappe.get_doc("Mandate", self.name).end_date, END)  # nothing was renewed

	def test_only_a_signed_mandate_that_is_not_archived_can_be_renewed(self):
		draft = self.mandate(self.agent_seller("Draft"), start_date=START)
		as_user("agent")
		with self.assertRaises(frappe.ValidationError):
			mandates.renew_mandate(draft, NEW_END, "p711_draft.pdf", b64(PDF))
		as_user("company_admin")
		mandates.set_mandate_archived(self.name)
		with self.assertRaises(frappe.ValidationError):
			self.renew(NEW_END, who="company_admin")

	def test_the_renewal_document_is_private_and_opened_only_by_who_may_read_the_mandate(self):
		self.renew(NEW_END)
		url = frappe.get_doc("Mandate", self.name).renewals[0].signed_document
		file = frappe.get_doc("File", {"file_url": url})
		self.assertEqual((file.is_private, file.attached_to_field), (1, "renewal_document"))
		as_user("agent")
		self.assertTrue(frappe.has_permission("File", "read", doc=file))
