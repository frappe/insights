import os
import subprocess
import sys
import unittest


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
        path = hooks.has_permission.get(doctype)
        if path:
            check = frappe.get_attr(path)
            assert check(frappe._dict(doctype=doctype), "read", "Administrator") is True
elif entry == "after_request":
    for path in hooks.after_request:
        check = frappe.get_attr(path)
        frappe.call(check, response=None, request=None)
elif entry == "boot":
    path = getattr(hooks, "extend_bootinfo", None)
    if path:
        frappe.get_attr(path)(frappe._dict())

heavy = sorted({name.split(".")[0] for name in sys.modules} & {
    "pandas", "numpy", "pyarrow", "ibis", "duckdb"
})
assert not heavy, (entry, heavy)
"""
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(sys.path)
        for entry in ("page_renderer", "app_permission", "desk_permission", "after_request", "boot"):
            with self.subTest(entry=entry):
                result = subprocess.run(
                    [sys.executable, "-c", script, entry],
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
