# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import os

import ibis
from frappe.utils import get_files_path


def get_sqlite_connection(data_source):
    database_path = get_files_path(is_private=1)
    database_path = os.path.join(database_path, f"{data_source.database_name}.sqlite")
    # absolute: a relative path is read from the working directory (`sites/` under a bench)
    return ibis.sqlite.connect(os.path.abspath(database_path))
