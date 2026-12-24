import os
import subprocess
import sys
import unittest

from insights import desk_islands


class TestRequestImports(unittest.TestCase):
    # @feature tooling.request-imports
    def test_unrelated_requests_leave_the_analytics_libraries_unloaded(self):
        script = """
import importlib
import sys

import frappe

frappe.local.conf = frappe._dict()
frappe.local.flags = frappe._dict(in_install=True)

from insights import hooks

entry = sys.argv[1]
if entry == "page_renderer":
    frappe.get_attr(hooks.page_renderer)
elif entry == "app_permission":
    check = frappe.get_attr(hooks.add_to_apps_screen[0]["has_permission"])
    assert check("Administrator") is True
elif entry == "desk_permission":
    importlib.import_module("insights.desk")
    importlib.import_module("insights.permissions")
    for doctype in ("Dashboard Chart", "Number Card"):
        check = frappe.get_attr(hooks.has_permission[doctype])
        assert check(frappe._dict(doctype=doctype), "read", "Administrator") is True
elif entry == "after_request":
    for path in hooks.after_request:
        check = frappe.get_attr(path)
        frappe.call(check, response=None, request=None)
elif entry == "boot":
    frappe.get_attr(hooks.extend_bootinfo)(frappe._dict())
elif entry == "every_hook":
    # each hook another app's request can reach; scheduler, install and Insights' own link search are left out
    paths = [hooks.page_renderer, hooks.add_to_apps_screen[0]["has_permission"], *hooks.after_request]
    paths += [*hooks.has_permission.values(), *hooks.permission_query_conditions.values()]
    for events in hooks.doc_events.values():
        for handlers in events.values():
            paths += [handlers] if isinstance(handlers, str) else handlers
    if hasattr(hooks, "extend_bootinfo"):
        paths.append(hooks.extend_bootinfo)
    assert len(paths) > 10, paths
    for path in paths:
        frappe.get_attr(path)

heavy = sorted({name.split(".")[0] for name in sys.modules} & {
    "pandas", "numpy", "pyarrow", "ibis", "duckdb"
})
assert not heavy, (entry, heavy)
"""
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(sys.path)
        entries = ["page_renderer", "app_permission", "after_request", "every_hook"]
        if desk_islands():
            entries += ["desk_permission", "boot"]
        for entry in entries:
            with self.subTest(entry=entry):
                result = subprocess.run(
                    [sys.executable, "-c", script, entry],
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
