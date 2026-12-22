# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import ibis

from .local_files import get_local_database_path


def get_sqlite_connection(data_source):
    return ibis.sqlite.connect(get_local_database_path(data_source.database_name, ".sqlite"))
