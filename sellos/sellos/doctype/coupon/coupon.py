# P6.01 a discount code. The fields are here; P6.05 adds the rules that apply it.
import frappe
from frappe import _
from frappe.model.document import Document


class Coupon(Document):
	def autoname(self):
		self.code = (self.code or "").strip().upper()
		self.name = self.code

	def validate(self):
		self.code = (self.code or "").strip().upper()
		if not self.code:
			frappe.throw(_("A coupon needs a code."))
		if (self.value or 0) <= 0:
			frappe.throw(_("The value must be more than 0."))
		if self.discount_type == "Percent" and self.value > 100:
			frappe.throw(_("A percent discount can not be more than 100."))
		for field in ("redemption_limit", "cycles", "redeemed"):
			if (self.get(field) or 0) < 0:
				frappe.throw(_("{0} can not be less than 0.").format(_(self.meta.get_label(field))))
		if self.redemption_limit and (self.redeemed or 0) > self.redemption_limit:
			frappe.throw(_("The coupon has more redemptions than its limit."))

	def on_trash(self):
		frappe.throw(_("Coupons are kept as a record. Switch one off instead."), frappe.PermissionError)
