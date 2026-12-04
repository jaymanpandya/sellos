"""SOS-P6-01: the billing records on the control site: Plan limits, Coupon, Subscription, Invoice, Payment."""

import frappe
from frappe.tests import IntegrationTestCase

from sellos.access.roles import ensure_roles
from sellos.sellos.doctype.plan.plan import LIMIT_FIELDS, limits_of
from sellos.testing.users import TEST_USERS, create_test_users

RECORDS = ("Plan", "Coupon", "Subscription", "Invoice", "Payment")


class TestBillingRecords(IntegrationTestCase):
	"""SOS-P6-01: all five records exist, a plan has limits, a subscription links one company to one plan."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		frappe.set_user(TEST_USERS["platform_admin"]["email"])

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def plan(self, name="P601 Growth", **values):
		return frappe.get_doc(
			{
				"doctype": "Plan",
				"plan_name": name,
				"max_users": 10,
				"max_listings": 100,
				"monthly_price": 4999,
				**values,
			}
		).insert()

	def tenant(self, tenant_id="p601acme"):
		return frappe.get_doc(
			{
				"doctype": "Tenant",
				"tenant_id": tenant_id,
				"company_name": "P601 Acme Realty",
				"admin_email": f"owner-{tenant_id}@example.com",
			}
		).insert()

	def subscription(self, tenant="p601acme", plan="P601 Growth", **values):
		return frappe.get_doc(
			{
				"doctype": "Subscription",
				"tenant": tenant,
				"plan": plan,
				"start_date": "2026-12-01",
				**values,
			}
		).insert()

	def invoice(self, subscription, **values):
		return frappe.get_doc(
			{
				"doctype": "Invoice",
				"subscription": subscription,
				"invoice_date": "2026-12-01",
				"amount": 5000,
				"discount": 1000,
				**values,
			}
		).insert()

	def test_all_five_records_exist_and_only_a_platform_admin_has_them(self):
		for doctype in RECORDS:
			with self.subTest(doctype=doctype):
				self.assertTrue(frappe.db.exists("DocType", doctype))
				roles = {p.role for p in frappe.get_meta(doctype).permissions}
				self.assertIn("SellOS Platform Admin", roles)
				self.assertFalse(roles & {"SellOS Company Admin", "SellOS Agent", "SellOS Client"})

	def test_a_plan_defines_limits_and_prices_and_keeps_the_stub_fields(self):
		plan = self.plan(max_projects=5, max_leads=2000, max_storage_mb=1024, yearly_price=49990)
		saved = frappe.get_doc("Plan", "P601 Growth")
		self.assertEqual(
			limits_of(saved),
			{
				"max_users": 10,
				"max_listings": 100,
				"max_projects": 5,
				"max_leads": 2000,
				"max_storage_mb": 1024,
			},
		)
		self.assertEqual(set(limits_of(saved)), set(LIMIT_FIELDS))
		self.assertEqual((saved.monthly_price, saved.yearly_price, saved.currency), (4999, 49990, "INR"))
		self.assertEqual(plan.enabled, 1)

	def test_an_empty_limit_means_no_limit_and_a_negative_one_is_refused(self):
		self.plan("P601 Bare", max_users=0, max_listings=0, monthly_price=0)
		self.assertTrue(all(v == 0 for v in limits_of(frappe.get_doc("Plan", "P601 Bare")).values()))
		with self.assertRaises(frappe.ValidationError):
			self.plan("P601 Bad", max_listings=-1)

	def test_a_subscription_links_one_company_to_one_plan(self):
		self.plan()
		self.tenant()
		sub = self.subscription()
		saved = frappe.get_doc("Subscription", sub.name)
		self.assertEqual((saved.tenant, saved.plan, saved.status), ("p601acme", "P601 Growth", "Active"))
		self.plan("P601 Other")
		with self.assertRaises(frappe.ValidationError):
			self.subscription(plan="P601 Other")  # the same company, a second live subscription
		sub.status = "Cancelled"
		sub.save()
		self.assertTrue(frappe.get_doc("Subscription", sub.name).cancelled_on)
		self.assertEqual(self.subscription(plan="P601 Other").plan, "P601 Other")

	def test_a_subscription_needs_a_real_company_and_an_enabled_plan(self):
		self.plan("P601 Off", enabled=0)
		self.tenant()
		with self.assertRaises(frappe.ValidationError):
			self.subscription(plan="P601 Off")
		self.plan()
		with self.assertRaises(frappe.LinkValidationError):
			self.subscription(tenant="p601nobody")

	def test_a_coupon_holds_type_value_expiry_limit_and_cycles(self):
		coupon = frappe.get_doc(
			{
				"doctype": "Coupon",
				"code": " launch20 ",
				"discount_type": "Percent",
				"value": 20,
				"expires_on": "2027-03-31",
				"redemption_limit": 50,
				"cycles": 3,
			}
		).insert()
		saved = frappe.get_doc("Coupon", "LAUNCH20")
		self.assertEqual(saved.name, coupon.name)
		self.assertEqual(
			(saved.discount_type, saved.value, str(saved.expires_on), saved.redemption_limit, saved.cycles),
			("Percent", 20, "2027-03-31", 50, 3),
		)
		self.assertEqual(saved.redeemed, 0)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "Coupon", "code": "TOOMUCH", "value": 150}).insert()
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "Coupon", "code": "ZERO", "value": 0}).insert()

	def test_a_subscription_can_hold_a_coupon_unless_it_is_switched_off(self):
		self.plan()
		self.tenant()
		frappe.get_doc({"doctype": "Coupon", "code": "OFF10", "value": 10, "enabled": 0}).insert()
		with self.assertRaises(frappe.ValidationError):
			self.subscription(coupon="OFF10")
		frappe.get_doc({"doctype": "Coupon", "code": "ON10", "value": 10}).insert()
		self.assertEqual(self.subscription(coupon="ON10").coupon, "ON10")

	def test_an_invoice_belongs_to_a_subscription_and_works_out_its_total(self):
		self.plan()
		self.tenant()
		sub = self.subscription()
		inv = frappe.get_doc("Invoice", self.invoice(sub.name).name)
		self.assertEqual((inv.tenant, inv.total, inv.status), ("p601acme", 4000, "Draft"))
		with self.assertRaises(frappe.ValidationError):
			self.invoice(sub.name, discount=6000)

	def test_payments_move_an_invoice_to_paid(self):
		self.plan()
		self.tenant()
		inv = self.invoice(self.subscription().name, status="Issued")
		pay = {"doctype": "Payment", "invoice": inv.name, "paid_on": "2026-12-05"}
		first = frappe.get_doc({**pay, "amount": 1500}).insert()
		self.assertEqual(first.tenant, "p601acme")
		mid = frappe.get_doc("Invoice", inv.name)
		self.assertEqual((mid.amount_paid, mid.status), (1500, "Issued"))
		frappe.get_doc({**pay, "amount": 2500, "method": "UPI"}).insert()
		done = frappe.get_doc("Invoice", inv.name)
		self.assertEqual((done.amount_paid, done.status), (4000, "Paid"))

	def test_a_payment_needs_an_issued_invoice_and_an_amount(self):
		self.plan()
		self.tenant()
		draft = self.invoice(self.subscription().name)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{"doctype": "Payment", "invoice": draft.name, "amount": 100, "paid_on": "2026-12-05"}
			).insert()
		draft.status = "Issued"
		draft.save()
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{"doctype": "Payment", "invoice": draft.name, "amount": 0, "paid_on": "2026-12-05"}
			).insert()

	def test_nothing_is_deleted(self):
		self.plan()
		self.tenant()
		sub = self.subscription()
		inv = self.invoice(sub.name, status="Issued")
		pay = frappe.get_doc(
			{"doctype": "Payment", "invoice": inv.name, "amount": 100, "paid_on": "2026-12-05"}
		).insert()
		coupon = frappe.get_doc({"doctype": "Coupon", "code": "KEEP5", "value": 5}).insert()
		for doc in (pay, inv, sub, coupon, frappe.get_doc("Plan", "P601 Growth")):
			with self.subTest(doctype=doc.doctype), self.assertRaises(frappe.PermissionError):
				doc.delete()

	def test_a_company_user_cannot_read_a_billing_record(self):
		for role in ("company_admin", "agent", "client", "channel_partner"):
			frappe.set_user(TEST_USERS[role]["email"])
			for doctype in RECORDS:
				with self.subTest(role=role, doctype=doctype):
					self.assertFalse(frappe.has_permission(doctype, "read"))
