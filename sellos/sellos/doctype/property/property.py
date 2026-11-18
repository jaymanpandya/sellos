# SOS-P4-01 a secondary property (a resale or a rental), with its status and the log of its changes.
from sellos.crm.base import ArchiveOnly, stamp_archive
from sellos.inventory.records import check_measures, log_status


class Property(ArchiveOnly):
	def validate(self):
		self.title = " ".join((self.title or "").split())
		check_measures(self)
		log_status(self)
		stamp_archive(self)
