import frappe
from frappe.translate import get_all_translations

from insights.compat import NOT_RATE_LIMITED


@frappe.whitelist(allow_guest=True, methods=["GET"], **NOT_RATE_LIMITED)  # nosemgrep: guest-whitelisted-method  # fmt: skip
def get_translations():
    language = None
    if frappe.session.user != "Guest":
        language = frappe.db.get_value("User", frappe.session.user, "language")
    if not language:
        language = frappe.db.get_single_value("System Settings", "language")
    return get_all_translations(language)
