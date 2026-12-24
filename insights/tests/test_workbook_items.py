"""A workbook's ordering reaches the workbook's own items.

`update_sort_orders` writes straight to the row, so the permission query that
scopes reading a query, a chart or a folder never sees the write. Write access is
held on the workbook, and the item named in the request is what says whether that
access covers it.
"""

import frappe
from frappe.utils.password import get_decrypted_password

from insights.api import run_doc_method
from insights.api.workbooks import create_folder, update_sort_orders
from insights.tests.base import InsightsIntegrationTestCase
from insights.tests.factories import (
    DT,
    as_user,
    create_test_chart,
    create_test_dashboard,
    create_test_query,
    create_test_workbook,
    delete_users,
    execute_test_query,
)
from insights.tests.permissions_utils import USER_1, USER_2, create_test_users
from insights.tests.test_run_as_owner import as_http_request

OWNER = USER_1
OTHER = USER_2


class OrderingReachesOwnItemsOnly:
    """The rules. Both `enable_permissions` settings run them."""

    ENABLE_PERMISSIONS = 0

    @classmethod
    def before_class(cls):
        create_test_users()
        cls.owner_workbook = create_test_workbook(OWNER, title="Sorting Owner Workbook").name
        cls.owner_query = create_test_query(OWNER, cls.owner_workbook, title="Sorting Owner Query").name
        cls.owner_chart = create_test_chart(OWNER, cls.owner_workbook, title="Sorting Owner Chart").name
        with as_user(OWNER):
            cls.owner_folder = create_folder(cls.owner_workbook, "Owner Folder", "query")

        cls.other_workbook = create_test_workbook(OTHER, title="Sorting Other Workbook").name
        cls.other_query = create_test_query(OTHER, cls.other_workbook, title="Sorting Other Query").name
        with as_user(OTHER):
            cls.other_folder = create_folder(cls.other_workbook, "Other Folder", "query")

    @classmethod
    def after_class(cls):
        for name in (cls.owner_workbook, cls.other_workbook):
            frappe.delete_doc(DT.WORKBOOK, name, force=True, ignore_permissions=True)
        delete_users(OWNER, OTHER)

    def before_test(self):
        self.set_team_permissions(self.ENABLE_PERMISSIONS)

    def sort_order_of(self, doctype, name):
        return frappe.db.get_value(doctype, name, "sort_order")

    # @feature workbook.reorder
    def test_a_workbook_owner_orders_their_own_items(self):
        """The baseline the refusals below are measured against."""
        with self.as_user(OTHER):
            update_sort_orders(
                self.other_workbook,
                [
                    {"type": "query", "name": self.other_query, "sort_order": 7},
                    {"type": "folder", "name": self.other_folder, "sort_order": 3},
                ],
            )
        self.assertEqual(self.sort_order_of(DT.QUERY, self.other_query), 7)
        self.assertEqual(self.sort_order_of("Insights Folder", self.other_folder), 3)

    # @feature workbook.folders
    def test_an_item_can_be_moved_into_a_folder_of_the_same_workbook(self):
        with self.as_user(OTHER):
            update_sort_orders(
                self.other_workbook,
                [
                    {
                        "type": "query",
                        "name": self.other_query,
                        "sort_order": 1,
                        "folder": self.other_folder,
                    }
                ],
            )
        self.assertEqual(frappe.db.get_value(DT.QUERY, self.other_query, "folder"), self.other_folder)

    # @feature permissions.viewer-cannot-edit
    def test_a_query_in_another_workbook_is_not_reordered(self):
        before = self.sort_order_of(DT.QUERY, self.owner_query)
        with self.as_user(OTHER), self.assertRaises(frappe.PermissionError):
            update_sort_orders(
                self.other_workbook,
                [{"type": "query", "name": self.owner_query, "sort_order": 99}],
            )
        self.assertEqual(self.sort_order_of(DT.QUERY, self.owner_query), before)

    # @feature permissions.viewer-cannot-edit
    def test_a_chart_in_another_workbook_is_not_reordered(self):
        before = self.sort_order_of(DT.CHART, self.owner_chart)
        with self.as_user(OTHER), self.assertRaises(frappe.PermissionError):
            update_sort_orders(
                self.other_workbook,
                [{"type": "chart", "name": self.owner_chart, "sort_order": 99}],
            )
        self.assertEqual(self.sort_order_of(DT.CHART, self.owner_chart), before)

    # @feature permissions.viewer-cannot-edit
    def test_a_folder_in_another_workbook_is_not_reordered(self):
        before = self.sort_order_of("Insights Folder", self.owner_folder)
        with self.as_user(OTHER), self.assertRaises(frappe.PermissionError):
            update_sort_orders(
                self.other_workbook,
                [{"type": "folder", "name": self.owner_folder, "sort_order": 99}],
            )
        self.assertEqual(self.sort_order_of("Insights Folder", self.owner_folder), before)

    # @feature permissions.viewer-cannot-edit
    def test_an_item_is_not_moved_into_a_folder_of_another_workbook(self):
        with self.as_user(OTHER), self.assertRaises(frappe.PermissionError):
            update_sort_orders(
                self.other_workbook,
                [
                    {
                        "type": "query",
                        "name": self.other_query,
                        "sort_order": 1,
                        "folder": self.owner_folder,
                    }
                ],
            )
        self.assertNotEqual(frappe.db.get_value(DT.QUERY, self.other_query, "folder"), self.owner_folder)

    # @feature workbook.reorder
    def test_a_malformed_item_is_refused_with_a_message(self):
        """A missing key used to raise KeyError, so one bad entry was a 500."""
        with self.as_user(OWNER), self.assertRaises(frappe.ValidationError):
            update_sort_orders(self.owner_workbook, [{"name": self.owner_query, "type": "query"}])

        with self.as_user(OWNER), self.assertRaises(frappe.ValidationError):
            update_sort_orders(self.owner_workbook, [{"name": self.owner_query, "sort_order": 0}])

    # @feature permissions.request-body-not-trusted
    def test_a_filter_set_is_not_an_item_name(self):
        """One name is one document. A filter set would reach every row it
        matches, in any workbook."""
        before = self.sort_order_of(DT.QUERY, self.owner_query)
        with self.as_user(OTHER), self.assertRaises(frappe.ValidationError):
            update_sort_orders(
                self.other_workbook,
                [
                    {
                        "type": "query",
                        "name": {"title": "Sorting Owner Query"},
                        "sort_order": 99,
                    }
                ],
            )
        self.assertEqual(self.sort_order_of(DT.QUERY, self.owner_query), before)

    # @feature workbook.reorder
    def test_an_item_that_no_longer_exists_is_skipped(self):
        """The client sends the whole list after a drag, so one stale name in it
        must not stop the rest of the list from being ordered."""
        before = self.sort_order_of(DT.QUERY, self.other_query)
        with self.as_user(OTHER):
            update_sort_orders(
                self.other_workbook,
                [
                    {"type": "query", "name": "does-not-exist", "sort_order": 1},
                    {"type": "query", "name": self.other_query, "sort_order": before + 5},
                ],
            )

        self.assertEqual(self.sort_order_of(DT.QUERY, self.other_query), before + 5)


class TestOrderingReachesOwnItemsOnly(OrderingReachesOwnItemsOnly, InsightsIntegrationTestCase):
    ENABLE_PERMISSIONS = 0


class TestOrderingReachesOwnItemsOnlyWithTeamPermissions(
    OrderingReachesOwnItemsOnly, InsightsIntegrationTestCase
):
    ENABLE_PERMISSIONS = 1


class TestDuplicate(InsightsIntegrationTestCase):
    """A duplicate is a copy in the same workbook, under a copy title."""

    @classmethod
    def before_class(cls):
        create_test_users()
        cls.workbook = create_test_workbook(OWNER, title="Duplicate Workbook").name

    @classmethod
    def after_class(cls):
        frappe.delete_doc(DT.WORKBOOK, cls.workbook, force=True, ignore_permissions=True)
        delete_users(OWNER, OTHER)

    # @feature query.duplicate
    def test_a_duplicated_query_keeps_the_pipeline_under_a_copy_title(self):
        operations = [
            {
                "type": "source",
                "table": {"type": "table", "data_source": "Site DB", "table_name": "tabToDo"},
            },
            {"type": "limit", "limit": 5},
        ]
        query = create_test_query(OWNER, self.workbook, title="Duplicate Source Query", operations=operations)
        with self.as_user(OWNER):
            query.append("variables", {"variable_name": "token", "variable_value": "s3cret"})
            query.save()
        frappe.db.set_value(DT.QUERY, query.name, {"kept_for_desk": 1, "old_name": "old-query"})

        # the browser sends its own copy of the document, which may be stale
        sent = {"doctype": DT.QUERY, "name": query.name, "title": "Stale", "operations": []}
        with self.as_user(OWNER), as_http_request():
            copy_name = run_doc_method("duplicate", frappe.as_json(sent))

        copy = frappe.get_doc(DT.QUERY, copy_name)

        self.assertNotEqual(copy.name, query.name)
        self.assertEqual(copy.title, "Duplicate Source Query (Copy)")
        self.assertEqual(copy.workbook, self.workbook)
        self.assertEqual(frappe.parse_json(copy.operations), operations)
        # a link by the old name opens the original, and the copy is not kept only for desk
        self.assertIsNone(copy.old_name)
        self.assertFalse(copy.kept_for_desk)
        # the copy names the variable, and its author fills in the secret again
        self.assertEqual([row.variable_name for row in copy.variables], ["token"])
        self.assertIsNone(
            get_decrypted_password(
                "Insights Query Variable", copy.variables[0].name, "variable_value", raise_exception=False
            )
        )

        # the copy runs on its own: the same columns, under the pipeline's own limit
        result = execute_test_query(copy_name)
        self.assertEqual(
            [col["name"] for col in result["columns"]],
            [col["name"] for col in execute_test_query(query.name)["columns"]],
        )
        self.assertLessEqual(len(result["rows"]), 5)

    # @feature charts.duplicate
    def test_a_duplicated_chart_reads_the_same_query_under_a_copy_title(self):
        query = create_test_query(OWNER, self.workbook, title="Duplicate Chart Query")
        chart = create_test_chart(OWNER, self.workbook, query=query.name, title="Duplicate Source Chart")
        config = {"x_axis": {"dimension": {"column_name": "status"}}, "limit": 10}
        chart.config = config
        chart.save()
        frappe.db.set_value(DT.CHART, chart.name, {"kept_for_desk": 1, "old_name": "old-chart"})

        sent = {"doctype": DT.CHART, "name": chart.name, "title": "Stale", "config": {}}
        with self.as_user(OWNER), as_http_request():
            copy_name = run_doc_method("duplicate", frappe.as_json(sent))

        copy = frappe.get_doc(DT.CHART, copy_name)

        self.assertNotEqual(copy.name, chart.name)
        self.assertEqual(copy.title, "Duplicate Source Chart (Copy)")
        self.assertEqual(copy.workbook, self.workbook)
        self.assertEqual(copy.query, query.name)
        self.assertEqual(copy.chart_type, chart.chart_type)
        self.assertEqual(frappe.parse_json(copy.config), frappe.parse_json(chart.config))
        self.assertIsNone(copy.old_name)
        self.assertFalse(copy.kept_for_desk)

    # @feature dashboard.duplicate
    def test_a_duplicated_dashboard_shows_the_same_charts_and_filters_under_a_copy_title(self):
        query = create_test_query(OWNER, self.workbook, title="Duplicate Dashboard Query")
        chart = create_test_chart(OWNER, self.workbook, query=query.name, title="Duplicate Dashboard Chart")
        items = [
            {"id": "chart", "type": "chart", "chart": chart.name},
            {"id": "text", "type": "text", "text": "<p>Notes</p>"},
            {
                "id": "filter",
                "type": "filter",
                "filter_name": "Status",
                "filter_type": "String",
                "links": {chart.name: f"`{query.name}`.`status`"},
            },
        ]
        dashboard = create_test_dashboard(
            OWNER, self.workbook, title="Duplicate Source Dashboard", items=items
        )
        frappe.db.set_value(DT.DASHBOARD, dashboard.name, {"kept_for_desk": 1, "visibility": "Everyone"})

        # the browser sends its own copy of the document, which may be stale
        sent = {"doctype": DT.DASHBOARD, "name": dashboard.name, "title": "Stale", "items": []}
        with self.as_user(OWNER), as_http_request():
            copy_name = run_doc_method("duplicate", frappe.as_json(sent))

        copy = frappe.get_doc(DT.DASHBOARD, copy_name)

        self.assertNotEqual(copy.name, dashboard.name)
        self.assertEqual(copy.title, "Duplicate Source Dashboard (Copy)")
        self.assertEqual(copy.workbook, self.workbook)
        self.assertEqual(frappe.parse_json(copy.items), frappe.parse_json(dashboard.items))
        self.assertEqual([row.chart for row in copy.linked_charts], [chart.name])
        # the copy's route comes from its own title, not the original's
        self.assertEqual(copy.route, "duplicate-source-dashboard-copy")
        # a dashboard kept only for desk is dropped on export; its copy is not
        self.assertFalse(copy.kept_for_desk)
        # a new dashboard starts Private, whatever the original was shared with
        self.assertEqual(copy.visibility, "Private")

    # @feature dashboard.duplicate permissions.viewer-cannot-edit
    def test_a_reader_who_may_not_edit_the_workbook_cannot_duplicate_its_dashboard(self):
        dashboard = create_test_dashboard(OWNER, self.workbook, title="Duplicate Shared Dashboard")
        frappe.share.add(DT.DASHBOARD, dashboard.name, user=OTHER, read=1, notify=0)

        with self.as_user(OTHER):
            readable = frappe.get_doc(DT.DASHBOARD, dashboard.name)
            with self.assertRaises(frappe.PermissionError):
                readable.duplicate()

        self.assertEqual(
            frappe.db.count(
                DT.DASHBOARD, {"workbook": self.workbook, "title": "Duplicate Shared Dashboard (Copy)"}
            ),
            0,
        )


class TestRemove(InsightsIntegrationTestCase):
    """Removing an item deletes it, whatever else in the app names it."""

    @classmethod
    def before_class(cls):
        create_test_users()
        cls.workbook = create_test_workbook(OWNER, title="Remove Workbook").name

    @classmethod
    def after_class(cls):
        frappe.delete_doc(DT.WORKBOOK, cls.workbook, force=True, ignore_permissions=True)
        delete_users(OWNER, OTHER)

    # @feature workbook.remove-item
    def test_a_chart_on_a_dashboard_is_deleted_and_its_cells_go_with_it(self):
        """The sidebar's remove calls `frappe.client.delete`, which the grid's
        own link to the chart used to refuse."""
        query = create_test_query(OWNER, self.workbook, title="Remove Chart Query")
        chart = create_test_chart(OWNER, self.workbook, query=query.name, title="Remove Chart")
        kept = create_test_chart(OWNER, self.workbook, query=query.name, title="Kept Chart")
        with as_user(OWNER):
            dashboard = frappe.get_doc(
                {
                    "doctype": DT.DASHBOARD,
                    "title": "Remove Dashboard",
                    "workbook": self.workbook,
                    "items": [
                        {"id": "removed", "type": "chart", "chart": chart.name},
                        {"id": "kept", "type": "chart", "chart": kept.name},
                        {
                            "id": "filter",
                            "type": "filter",
                            "filter_name": "Status",
                            "filter_type": "String",
                            "links": {
                                chart.name: f"`{query.name}`.`status`",
                                kept.name: f"`{query.name}`.`status`",
                            },
                        },
                    ],
                }
            ).insert()

            frappe.delete_doc(DT.CHART, chart.name)

        self.assertFalse(frappe.db.exists(DT.CHART, chart.name))
        dashboard.reload()
        items = frappe.parse_json(dashboard.items)
        self.assertEqual([item["id"] for item in items], ["kept", "filter"])
        self.assertEqual(list(items[1]["links"]), [kept.name])
        self.assertEqual([row.chart for row in dashboard.linked_charts], [kept.name])
