"""MagicBricks saved search alerts. A card ends with its link."""

from sellos.scraper.alerts.base import AlertPortal


class MagicBricks(AlertPortal):
	key = "email-magicbricks"
	name = "MagicBricks"
	sender_domain = "magicbricks.com"
	subject_words = "alert, new properties, matching, saved search"
	link_hosts = ("magicbricks.com",)
