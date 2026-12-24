# Frappe v16 has these and Frappe v15 does not. Insights v3 runs on both, and CI
# tests only v16, so code that needs one imports it from here. The same goes for
# what Frappe v17 adds and v16 does not.
import inspect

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


# Frappe before v15.131.0 / v16.66.0 has no rate_limit argument
NOT_RATE_LIMITED = (
    {"rate_limit": None} if "rate_limit" in inspect.signature(frappe.whitelist).parameters else {}
)

# before Frappe v17, every signed-in user may call any whitelisted method
ALLOW_WEBSITE_USER = (
    {"allow_website_user": True}
    if "allow_website_user" in inspect.signature(frappe.whitelist).parameters
    else {}
)

__all__ = [
    "ALLOW_WEBSITE_USER",
    "NOT_RATE_LIMITED",
    "ServiceUnavailableError",
    "connection_for",
    "get_currency_precision",
]
