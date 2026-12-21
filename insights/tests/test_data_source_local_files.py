"""A local DuckDB or SQLite source reads a file in the site's private files, and no other.

Its database name is joined onto that folder, so a name with `..`, or an
absolute path, would open another site's files or the host's, and a DuckDB open
creates the file it does not find.
"""

import os
import shutil
import sqlite3
import tempfile

import frappe
from frappe.utils import get_files_path

import insights
from insights.tests.base import InsightsIntegrationTestCase
from insights.tests.factories import DT, create_user, delete_users

USER = "local_files_user@test.com"

EXTENSIONS = {"DuckDB": ".duckdb", "SQLite": ".sqlite"}


class TestLocalDatabaseFiles(InsightsIntegrationTestCase):
    @classmethod
    def before_class(cls):
        create_user(USER, first_name="Local Files", last_name="User", roles="Insights User")

    @classmethod
    def after_class(cls):
        delete_users(USER)

    def setUp(self):
        self.outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.outside, ignore_errors=True)
        # a sibling of private/files: the site's own folder, but not its private files
        self.sibling = os.path.join(os.path.dirname(get_files_path(is_private=1)), "local_files_test")
        self.addCleanup(self.remove_sibling)

    def remove_sibling(self):
        for extension in EXTENSIONS.values():
            for path in (f"{self.sibling}{extension}", f"{self.sibling}{extension}.tmp"):
                if os.path.isdir(path):
                    shutil.rmtree(path)
                elif os.path.exists(path):
                    os.remove(path)

    def outside_names(self):
        return {
            "a path that climbs out": "../local_files_test",
            "an absolute path": os.path.join(self.outside, "host_file"),
        }

    def new_source(self, database_type, database_name):
        doc = frappe.get_doc(
            {
                "doctype": DT.DATA_SOURCE,
                "title": "Local Files Test Source",
                "database_type": database_type,
                "database_name": database_name,
            }
        )
        # an unsaved source caches its connection under its name, None, for the next one to reuse
        doc.name = frappe.generate_hash()
        self.addCleanup(self.close_connection, doc.name)
        return doc

    def close_connection(self, name):
        if db := insights.db_connections.pop(name, None):
            db.disconnect()

    # @feature data-source.local-file-in-private-files
    def test_a_source_naming_a_file_outside_private_files_is_not_saved(self):
        for database_type in EXTENSIONS:
            for case, name in self.outside_names().items():
                with self.subTest(database_type=database_type, case=case):
                    with self.assertRaises(frappe.ValidationError):
                        self.new_source(database_type, name).insert()

    # @feature data-source.local-file-in-private-files
    def test_saving_a_name_outside_private_files_says_why(self):
        frappe.local.message_log = []
        with self.assertRaises(frappe.ValidationError):
            self.new_source("DuckDB", "../local_files_test").insert()
        self.assertIn(
            "The database file must be inside the site's private files folder",
            frappe.as_json(frappe.local.message_log),
        )

    # @feature data-source.local-file-in-private-files
    def test_a_connection_test_outside_private_files_fails_and_creates_nothing(self):
        for database_type, extension in EXTENSIONS.items():
            for case, name in self.outside_names().items():
                with self.subTest(database_type=database_type, case=case):
                    # a test runs on the document as the form sent it, unsaved and unvalidated
                    with self.assertRaises(frappe.ValidationError):
                        self.new_source(database_type, name).attempt_connection()

                    target = (
                        f"{self.sibling}{extension}"
                        if name.startswith("..")
                        else os.path.join(self.outside, f"host_file{extension}")
                    )
                    self.assertFalse(os.path.exists(target), target)
                    self.assertFalse(os.path.exists(f"{target}.tmp"), target)

    # @feature data-source.local-file-in-private-files
    def test_a_duckdb_name_that_starts_with_http_but_is_no_url_is_a_local_file(self):
        """Read as a URL, such a name would skip the folder check and reach DuckDB's attach."""
        for name in ("http/../../local_files_test", "https:/../../local_files_test"):
            with self.subTest(name=name):
                with self.assertRaises(frappe.ValidationError):
                    self.new_source("DuckDB", name).insert()
                with self.assertRaises(frappe.ValidationError):
                    self.new_source("DuckDB", name).attempt_connection()

                for target in (f"{self.sibling}.duckdb", os.path.abspath(name)):
                    self.assertFalse(os.path.exists(target), target)
                    self.assertFalse(os.path.exists(f"{target}.tmp"), target)

    # @feature data-source.local-file-in-private-files
    def test_who_may_not_edit_the_source_reads_no_file_name_in_its_connection_error(self):
        name = "../local_files_test"
        frappe.local.message_log = []
        with self.as_user(USER), self.assertRaises(frappe.ValidationError):
            self.new_source("DuckDB", name).attempt_connection()
        self.assertNotIn(name, frappe.as_json(frappe.local.message_log))

    # @feature data-source.local-file-in-private-files
    def test_a_name_the_file_system_cannot_take_is_refused(self):
        for database_type in EXTENSIONS:
            with self.subTest(database_type=database_type):
                with self.assertRaises(frappe.ValidationError):
                    self.new_source(database_type, "sales\0").insert()
                with self.assertRaises(frappe.ValidationError):
                    self.new_source(database_type, "sales\0").attempt_connection()

    # @feature data-source.local-file-in-private-files
    def test_a_sqlite_file_in_a_private_files_folder_lists_its_tables(self):
        folder = os.path.join(get_files_path(is_private=1), "local_files_test")
        os.makedirs(folder, exist_ok=True)
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        con = sqlite3.connect(os.path.join(folder, "sales.sqlite"))
        con.execute("create table orders (id integer)")
        con.close()

        self.assertEqual(self.new_source("SQLite", "local_files_test/sales").get_table_list(), ["orders"])
