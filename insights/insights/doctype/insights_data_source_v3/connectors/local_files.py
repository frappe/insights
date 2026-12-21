# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import os

import frappe
from frappe.utils import get_files_path


def get_local_database_path(database_name: str, extension: str) -> str:
    """The file a local DuckDB or SQLite source names, inside the site's private files.

    A name that leads out of that folder, by `..`, an absolute path or a link, would
    open another site's files or the host's, so it is refused before anything opens it.
    """
    folder = os.path.realpath(get_files_path(is_private=1))
    path = os.path.realpath(os.path.join(folder, f"{database_name}{extension}"))
    if os.path.commonpath((folder, path)) != folder:
        frappe.throw(
            f"The database file must be inside the site's private files folder: {database_name}",
            frappe.ValidationError,
        )
    return path
