"""The review queue's methods (SOS-P3-17). Only the Platform Admin works the queue, on the control site. The two roll
ups are the only market figures a company site is given: approved figures at building and project level, with no
party's name (SOS-P3-01's role checked API; the readers are those of SOS-P3-08's comparables)."""

import json

from sellos.access.registry import sellos_api
from sellos.access.roles import AGENT, COMPANY_ADMIN, PLATFORM_ADMIN, SALES_MANAGER
from sellos.intel.legiscore import figures

READERS = (PLATFORM_ADMIN, COMPANY_ADMIN, SALES_MANAGER, AGENT)


def _values(values):
	return json.loads(values) if isinstance(values, str) else (values or {})


@sellos_api(PLATFORM_ADMIN)
def get_review_queue(status="Pending"):
	"""The figures with the given status (Pending by default), each with its source PDF, confidence and extractor,
	and the counts of every status."""
	return {"counts": figures.counts(), "figures": figures.list_queue(status)}


@sellos_api(PLATFORM_ADMIN)
def get_figure_log(figure):
	"""The logged actions on one figure, oldest first."""
	return figures.list_log(figure)


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def approve_figure(figure):
	"""Approve a waiting figure as extracted."""
	return {"figure": figures.approve(figure), "counts": figures.counts()}


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def correct_figure(figure, values):
	"""Approve a waiting figure with the person's own values; the correction is kept for that document."""
	return {"figure": figures.correct(figure, _values(values)), "counts": figures.counts()}


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def reject_figure(figure, reason=None):
	"""Reject a waiting figure. It is never rolled up."""
	return {"figure": figures.reject(figure, reason), "counts": figures.counts()}


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def enter_figure_manually(source_key, values):
	"""Type the figures of a source from its PDF. They wait in the queue like any extracted figure."""
	return {"figure": figures.enter_manually(source_key, _values(values)), "counts": figures.counts()}


@sellos_api(*READERS)
def get_building_figures(building=None):
	"""Approved transactions rolled up per building. No party's name."""
	return figures.building_rollup(building)


@sellos_api(*READERS)
def get_project_figures(project=None):
	"""Approved sold and booked inventory per project, with its dated series. No party's name."""
	return figures.project_rollup(project)
