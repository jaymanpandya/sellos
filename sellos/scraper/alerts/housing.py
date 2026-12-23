"""Housing.com saved search alerts. A card ends with its "View details" link."""

from sellos.scraper.alerts.base import AlertPortal


class Housing(AlertPortal):
	key = "email-housing"
	name = "Housing.com"
	sender_domain = "housing.com"
	subject_words = "alert, new properties, matching your search, saved search"
	link_hosts = ("housing.com",)
