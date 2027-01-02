"""Two people can hold one document open, and `insights.api.save_doc` keeps both edits.

A client sends the fields it changed and the `modified` it read. A save from an
outdated copy is refused, so the client can bring the other change in first.
"""

import frappe
from frappe.utils import add_to_date, set_request

from insights.api import get_doc, save_doc
from insights.tests.base import InsightsIntegrationTestCase
from insights.tests.factories import (
    DT,
    create_test_chart,
    create_test_query,
    create_test_workbook,
    delete_users,
)
from insights.tests.permissions_utils import USER_1, USER_2, create_test_users

OWNER = USER_1
OTHER = USER_2


class TestSaveDoc(InsightsIntegrationTestCase):
    @classmethod
    def before_class(cls):
        create_test_users()
        cls.workbook = create_test_workbook(OWNER, title="Save Doc Workbook").name
        cls.query = create_test_query(OWNER, cls.workbook, title="Save Doc Query").name
        cls.other_workbook = create_test_workbook(OTHER, title="Save Doc Other Workbook").name

    @classmethod
    def after_class(cls):
        for name in (cls.workbook, cls.other_workbook):
            frappe.delete_doc(DT.WORKBOOK, name, force=True, ignore_permissions=True)
        delete_users(OWNER, OTHER)

    def before_test(self):
        set_request(method="POST", path="/api/method/insights.api.save_doc")
        self.chart = create_test_chart(OWNER, self.workbook, query=self.query, title="Sales").name

    def stored(self, *fields):
        return frappe.db.get_value(DT.CHART, self.chart, fields)

    # @feature workbook.edit-together
    def test_a_save_from_an_outdated_copy_is_refused_and_changes_nothing(self):
        with self.as_user(OWNER):
            first = get_doc(DT.CHART, self.chart)
            second = get_doc(DT.CHART, self.chart)
            saved = save_doc(DT.CHART, self.chart, {"title": "Sales by month"}, str(first.modified))

            with self.assertRaises(frappe.TimestampMismatchError):
                save_doc(DT.CHART, self.chart, {"description": "Booked orders"}, str(second.modified))
            self.assertEqual(self.stored("title", "description"), ("Sales by month", None))

            save_doc(DT.CHART, self.chart, {"description": "Booked orders"}, str(saved.modified))
        self.assertEqual(self.stored("title", "description"), ("Sales by month", "Booked orders"))

    # @feature permissions.request-body-not-trusted
    def test_a_user_who_cannot_edit_the_document_cannot_save_it(self):
        """Neither the workbook nor the owner the request names decides it."""
        modified = str(self.stored("modified"))
        with self.as_user(OTHER), self.assertRaises(frappe.PermissionError):
            save_doc(
                DT.CHART,
                self.chart,
                {"title": "Taken", "workbook": self.other_workbook, "owner": OTHER},
                modified,
            )
        self.assertEqual(self.stored("title", "workbook"), ("Sales", self.workbook))

    # @feature permissions.request-body-not-trusted
    def test_a_save_changes_only_the_document_it_names(self):
        other = create_test_chart(OWNER, self.workbook, query=self.query, title="Costs").name
        with self.as_user(OWNER):
            save_doc(
                DT.CHART,
                self.chart,
                {"name": other, "owner": OTHER, "title": "Sales by month"},
                str(self.stored("modified")),
            )
        self.assertEqual(self.stored("title", "owner"), ("Sales by month", OWNER))
        self.assertEqual(frappe.db.get_value(DT.CHART, other, "title"), "Costs")

    # @feature permissions.request-body-not-trusted
    def test_a_doctype_the_editor_does_not_hold_is_refused(self):
        with self.assertRaises(frappe.PermissionError):
            save_doc("User", OWNER, {"first_name": "Taken"}, str(add_to_date(None)))
