# SOS-P4-01 a developer, the company that builds projects.
from sellos.crm.base import ArchiveOnly, stamp_archive


class Developer(ArchiveOnly):
	def validate(self):
		self.developer_name = " ".join((self.developer_name or "").split())
		stamp_archive(self)
