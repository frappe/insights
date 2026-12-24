"""The export limit a site gets when it upgrades.

See `insights/patches/set_max_export_rows.py`.
"""

import frappe

from insights.patches.set_max_export_rows import execute
from insights.tests.base import InsightsIntegrationTestCase

SETTINGS = "Insights Settings"
FIELD = "max_export_rows"


def stored_limit():
    return frappe.db.get_single_value(SETTINGS, FIELD)


class TestMaxExportRowsPatch(InsightsIntegrationTestCase):
    SAVEPOINT = "test_max_export_rows_patch"

    # @feature charts.export-rows
    def test_the_patch_sets_the_limit_when_none_is_stored(self):
        frappe.db.delete("Singles", {"doctype": SETTINGS, "field": FIELD})
        frappe.clear_cache(doctype=SETTINGS)

        execute()

        self.assertEqual(int(stored_limit()), 100_000)

    # @feature charts.export-rows
    def test_the_patch_keeps_a_limit_a_site_already_stored(self):
        frappe.db.set_single_value(SETTINGS, FIELD, 5000)

        execute()

        self.assertEqual(int(stored_limit()), 5000)
