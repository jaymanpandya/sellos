"""Watching buildings in the web app (SOS-P3-11). An Agent watches and unwatches buildings and sees which they
watch. Every call acts on the signed in user and nobody else."""

from sellos.access.registry import sellos_api
from sellos.access.roles import AGENT
from sellos.intel import watches


@sellos_api(AGENT)
def list_watched_buildings():
	return {"buildings": watches.watched_by(), "cap": watches.CAP_NOTE}


@sellos_api(AGENT, methods=["POST"])
def watch_building(building):
	return watches.watch(building)


@sellos_api(AGENT, methods=["POST"])
def unwatch_building(building):
	return watches.unwatch(building)
