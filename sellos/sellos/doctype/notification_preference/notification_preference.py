# SOS-P7-12 one person's choice for one alert type. Customer roles reach it only through the methods in
# sellos.crm.notification_preferences, which act on the signed in user.
from frappe.model.document import Document


class NotificationPreference(Document):
	pass
