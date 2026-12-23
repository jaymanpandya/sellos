"""99acres saved search alerts. A card starts with its title, which is the link."""

from sellos.scraper.alerts.base import AlertPortal


class Acres99(AlertPortal):
	key = "email-99acres"
	name = "99acres"
	sender_domain = "99acres.com"
	subject_words = "alert, new properties, matching, saved search"
	link_hosts = ("99acres.com",)
	link_first = True
