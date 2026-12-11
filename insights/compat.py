# Frappe v16 has these and Frappe v15 does not. Insights v3 runs on both, and CI
# tests only v16, so code that needs one imports it from here. The same goes for
# what Frappe v17 adds and v16 does not.
import frappe
from frappe.utils import cint

try:
    from frappe.exceptions import ServiceUnavailableError
except ImportError:

    class ServiceUnavailableError(Exception):
        http_status_code = 503


try:
    from frappe.utils import get_currency_precision
except ImportError:

    def get_currency_precision() -> int | None:
        # as Frappe v15's own `fmt_money` reads it
        return cint(frappe.db.get_default("currency_precision")) or None


try:
    from frappe.utils.logging import connection_for
except ImportError:

    def connection_for(doctype: str):
        # before Frappe v17, log DocTypes such as Activity Log live in the site database
        return frappe.db


__all__ = ["ServiceUnavailableError", "connection_for", "get_currency_precision"]
