"""The Total row of a Table chart, from the config to the number.

The average of two groups is not the sum of their averages, and a table may show
one page of its groups. So the total is a second run of the same measures with
no grouping. What is proven here is that it runs under everything that narrowed
the rows, and that it is left out wherever it would answer for other rows.
"""

from unittest.mock import patch

import frappe

from insights.api.authoring import get_chart_data as get_authoring_chart_data
from insights.insights.doctype.insights_data_source_v3 import ibis_utils
from insights.insights.doctype.insights_data_source_v3.insights_data_source_v3 import db_connections
from insights.tests.base import InsightsIntegrationTestCase
from insights.tests.factories import DT, as_user, delete_workbooks

WORKBOOK_TITLE = "Table Totals Test Workbook"
TODO_PREFIX = "Table Totals Test"

# the hours of a todo are the letters after the prefix, since `tabToDo` has no
# number of its own. Three Open and one Closed, so no group is as large as another,
# and a priority both groups hold
TODOS = [(10, "Open", "High"), (20, "Open", "Low"), (30, "Open", "High"), (90, "Closed", "High")]


def todo_operations():
    """A query over `tabToDo`, narrowed to this module's fixtures, with a number."""
    return [
        {
            "type": "source",
            "table": {"type": "table", "data_source": "Site DB", "table_name": "tabToDo"},
        },
        {
            "type": "filter",
            "column": {"type": "column", "column_name": "description"},
            "operator": "contains",
            "value": TODO_PREFIX,
        },
        {
            "type": "mutate",
            "new_name": "hours",
            "data_type": "Integer",
            "expression": {"type": "expression", "expression": f"description.length() - {len(TODO_PREFIX)}"},
        },
    ]


def dimension(name):
    return {"column_name": name, "dimension_name": name, "data_type": "String"}


def measure(name, column, aggregation):
    return {
        "measure_name": name,
        "column_name": column,
        "aggregation": aggregation,
        "data_type": "Decimal",
    }


TODO_COUNT = measure("Todos", "name", "count")
AVERAGE = measure("Average", "hours", "avg")
PRIORITIES = measure("Priorities", "priority", "count_distinct")
SHARE = {
    "measure_name": "Share",
    "data_type": "Decimal",
    "expression": {"type": "expression", "expression": "count_if(hours > 15) / count(name)"},
}


class TestTableTotals(InsightsIntegrationTestCase):
    SAVEPOINT = "test_table_totals"

    @classmethod
    def before_class(cls):
        cls.cleanup()
        for hours, status, priority in TODOS:
            frappe.get_doc(
                {
                    "doctype": "ToDo",
                    "description": TODO_PREFIX + "x" * hours,
                    "status": status,
                    "priority": priority,
                    "assigned_by": "Administrator",
                    "date": "2026-01-05" if status == "Open" else "2026-02-07",
                }
            ).insert(ignore_permissions=True)

    @classmethod
    def after_class(cls):
        cls.cleanup()

    @classmethod
    def cleanup(cls):
        delete_workbooks(title_prefix=WORKBOOK_TITLE)
        for todo in frappe.get_all(
            "ToDo", filters={"description": ["like", f"%{TODO_PREFIX}%"]}, pluck="name"
        ):
            frappe.delete_doc("ToDo", todo, force=True, ignore_permissions=True)

    def make_table(self, values, **config):
        workbook = frappe.get_doc({"doctype": DT.WORKBOOK, "title": WORKBOOK_TITLE}).insert()
        query = frappe.get_doc(
            {
                "doctype": DT.QUERY,
                "title": "Table Totals Test Query",
                "workbook": workbook.name,
                "use_live_connection": 1,
                "is_builder_query": 1,
                "operations": todo_operations(),
            }
        ).insert()
        chart = frappe.get_doc(
            {
                "doctype": DT.CHART,
                "title": "Table Totals Test Chart",
                "workbook": workbook.name,
                "query": query.name,
                "chart_type": "Table",
                "config": {
                    "rows": [dimension("status")],
                    "columns": [],
                    "values": values,
                    "order_by": [{"column": {"type": "column", "column_name": "status"}, "direction": "asc"}],
                    "show_column_totals": True,
                    **config,
                },
            }
        ).insert()
        return frappe.get_doc(DT.CHART, chart.name)

    def totals(self, chart, **kwargs):
        with db_connections():
            totals = chart.fetch(force=True, **kwargs).get("totals")
        return totals and {name: float(value) for name, value in totals.items()}

    # @feature charts.table-totals
    def test_the_total_of_a_measure_that_does_not_add_up_is_the_measure_over_every_row(self):
        """The groups read 90 and 20, 1 and 2/3, 1 and 2. None of the sums is a total."""
        chart = self.make_table([TODO_COUNT, AVERAGE, SHARE, PRIORITIES])

        expected = {"Todos": 4, "Average": 37.5, "Share": 0.75, "Priorities": 2}
        self.assertEqual(self.totals(chart), expected)

        with db_connections():
            built = get_authoring_chart_data(
                chart_type="Table",
                query=chart.query,
                config=frappe.parse_json(chart.config),
                chart_name=chart.name,
                force=True,
            )
        self.assertEqual({name: float(value) for name, value in built["totals"].items()}, expected)

    # @feature charts.table-totals charts.limit
    def test_every_page_of_a_table_prints_the_same_total(self):
        chart = self.make_table([TODO_COUNT, AVERAGE], limit=1)

        self.assertEqual(self.totals(chart, page=1), {"Todos": 4, "Average": 37.5})
        self.assertEqual(self.totals(chart, page=2), {"Todos": 4, "Average": 37.5})

    # @feature charts.table-totals permissions.chart-run-as-owner
    def test_a_reader_held_to_the_first_page_gets_no_total_over_the_rows_past_it(self):
        whole, cut = self.make_table([AVERAGE]), self.make_table([AVERAGE], limit=1)
        for chart in (whole, cut):
            frappe.db.set_value(DT.CHART, chart.name, "run_as_owner", 1)

        with as_user("Guest"):
            self.assertEqual(self.totals(whole), {"Average": 37.5})
            self.assertIsNone(self.totals(cut))

    # @feature charts.table-totals charts.limit permissions.chart-run-as-owner
    def test_a_limit_past_the_most_rows_one_read_gives_does_not_pass_for_the_whole_table(self):
        """The read stops at its own cap, so fewer rows than the limit is no proof that these are all."""
        chart = self.make_table([TODO_COUNT, AVERAGE], limit=2)
        frappe.db.set_value(DT.CHART, chart.name, "run_as_owner", 1)

        with patch.object(ibis_utils, "MAX_PAGE_SIZE", 1):
            self.assertEqual(self.totals(chart), {"Todos": 4, "Average": 37.5})
            with as_user("Guest"):
                self.assertIsNone(self.totals(chart))

    # @feature charts.table-totals
    def test_no_second_query_runs_for_a_page_that_already_adds_up(self):
        self.assertIsNone(self.totals(self.make_table([TODO_COUNT])))
        self.assertIsNone(self.totals(self.make_table([AVERAGE], show_column_totals=False)))

    # @feature charts.table-totals dashboard.card-filter
    def test_a_total_covers_only_the_rows_a_reader_s_card_filter_keeps(self):
        """A filter on a measure keeps groups and not rows, which a run with no
        groups cannot repeat, so no total is sent."""
        chart = self.make_table([TODO_COUNT, AVERAGE])
        by_group = {"column": "status", "operator": "=", "value": "Open"}
        by_measure = {"column": "Average", "operator": ">", "value": 50}

        self.assertEqual(self.totals(chart, card_filters=[by_group]), {"Todos": 3, "Average": 20})
        self.assertIsNone(self.totals(chart, card_filters=[by_group, by_measure]))

        month = {"column_name": "date", "dimension_name": "date", "data_type": "Date", "granularity": "month"}
        monthly = self.make_table([TODO_COUNT, AVERAGE], rows=[month], order_by=[])
        january = {"column": "date", "operator": "between", "value": ["2026-01-01", "2026-01-31"]}
        self.assertEqual(self.totals(monthly, card_filters=[january]), {"Todos": 3, "Average": 20})

    # @feature charts.table-totals charts.table-max-column-values
    def test_each_column_of_a_pivot_has_a_total_of_its_own_until_the_pivot_folds_a_tail(self):
        pivot = {"rows": [dimension("priority")], "columns": [dimension("status")], "order_by": []}

        self.assertEqual(self.totals(self.make_table([AVERAGE], **pivot)), {"Closed": 90, "Open": 20})
        self.assertIsNone(self.totals(self.make_table([AVERAGE], **pivot, max_column_values=1)))
