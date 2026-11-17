# SOS-P1-03 a pipeline stage a company chose in the setup wizard. The buyer pipeline (SOS-P1-07) uses them.
from frappe.model.document import Document

from sellos.crm import call_outcomes, pipeline


class PipelineStage(Document):
	def on_trash(self):
		# A stage with leads is never deleted (SOS-P1-07). The message says how many leads are on it.
		pipeline.ensure_deletable(self.name)
		# SOS-P1-21: an outcome that suggested this stage suggests nothing. This runs before the link check.
		call_outcomes.clear_suggestions(self.name)
