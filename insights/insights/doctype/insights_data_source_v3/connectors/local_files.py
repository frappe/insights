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
    # raised, not thrown: a connection error passes on its message only to who may edit the source
    refused = frappe.ValidationError(
        f"The database file must be inside the site's private files folder: {database_name}"
    )
    folder = os.path.realpath(get_files_path(is_private=1))
    try:
        path = os.path.realpath(os.path.join(folder, f"{database_name}{extension}"))
    except ValueError as e:  # a name the file system cannot take, such as one with a NUL byte
        raise refused from e
    if os.path.commonpath((folder, path)) != folder:
        raise refused
    return path
