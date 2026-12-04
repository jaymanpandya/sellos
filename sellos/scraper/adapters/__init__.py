"""The portal adapters, one file each (SOS-P6-08). Add a portal by writing its file and listing it here."""

from sellos.scraper.adapters.housing import ADAPTER as HOUSING
from sellos.scraper.adapters.magicbricks import ADAPTER as MAGICBRICKS
from sellos.scraper.adapters.ninety_nine_acres import ADAPTER as NINETY_NINE_ACRES
from sellos.scraper.adapters.nobroker import ADAPTER as NOBROKER

ADAPTERS = {a.key: a for a in (NINETY_NINE_ACRES, MAGICBRICKS, HOUSING, NOBROKER)}


def get(key):
	return ADAPTERS[key]
