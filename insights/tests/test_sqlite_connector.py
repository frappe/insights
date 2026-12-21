# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import os
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from insights.insights.doctype.insights_data_source_v3.connectors import sqlite


class TestSQLiteConnector(unittest.TestCase):
    def test_opens_the_site_file_whatever_the_working_directory(self):
        """The path was made relative (its leading `/` stripped), so it was read
        from the working directory: `sites/` under a bench, where it is missing."""
        with tempfile.TemporaryDirectory() as files, tempfile.TemporaryDirectory() as elsewhere:
            with sqlite3.connect(os.path.join(files, "shop.sqlite")) as db:
                db.execute("create table orders (id integer)")
            cwd = os.getcwd()
            os.chdir(elsewhere)
            try:
                with patch.object(sqlite, "get_files_path", return_value=files):
                    con = sqlite.get_sqlite_connection(SimpleNamespace(database_name="shop"))
                self.assertEqual(con.list_tables(), ["orders"])
            finally:
                os.chdir(cwd)
