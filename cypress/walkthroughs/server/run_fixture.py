"""Run one function of walkthrough_fixtures on a demo site and print its answer as JSON on the last line.

    cd <bench>/sites && ../env/bin/python run_fixture.py <site> <function> '<json kwargs>'

`bench execute` only runs functions of installed apps, and these live beside the stories, so this opens
the site the way `bench execute` does and calls the function. The fixture module refuses a site that is
not a demo site before it does anything.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import frappe
import walkthrough_fixtures


def main():
	site, name = sys.argv[1], sys.argv[2]
	kwargs = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
	function = getattr(walkthrough_fixtures, name)
	frappe.init(site=site, sites_path=os.getcwd())
	frappe.connect()
	try:
		result = function(**kwargs)
		frappe.db.commit()  # nosemgrep
		print(json.dumps(result))
	finally:
		frappe.destroy()


if __name__ == "__main__":
	main()
