"""A guest's dashboard reads are rate limited by IP. A signed-in reader's are not,
because an office shares one IP, and nor is the server's own image browser."""

import frappe
from werkzeug.test import EnvironBuilder

from insights.api.view import cancel_queries
from insights.preview_key import generate_preview_key
from insights.tests.base import InsightsIntegrationTestCase

LIMIT = 120  # cancel_queries' limit


class GuestRateLimit(InsightsIntegrationTestCase):
    def before_test(self):
        request_was = getattr(frappe.local, "request", None)
        ip_was = getattr(frappe.local, "request_ip", None)
        user_was = frappe.session.user
        self.addCleanup(setattr, frappe.local, "request", request_was)
        self.addCleanup(setattr, frappe.local, "request_ip", ip_was)
        self.addCleanup(frappe.set_user, user_was)
        self.request(headers={})
        # an IP of its own, so no other run's calls count here
        frappe.local.request_ip = frappe.generate_hash(length=12)

    def request(self, headers):
        frappe.local.request = EnvironBuilder(method="POST", headers=headers).get_request()

    def calls(self, n):
        for _ in range(n):
            cancel_queries([])

    # @feature shared.guest-rate-limit
    def test_a_guest_is_limited(self):
        frappe.set_user("Guest")
        self.calls(LIMIT)
        with self.assertRaises(frappe.RateLimitExceededError):
            cancel_queries([])

    # @feature shared.guest-rate-limit
    def test_a_signed_in_reader_is_not_counted(self):
        frappe.set_user("Administrator")
        self.calls(LIMIT + 1)
        frappe.set_user("Guest")
        cancel_queries([])

    # @feature shared.guest-rate-limit
    def test_the_image_browser_is_not_counted(self):
        frappe.set_user("Guest")
        with generate_preview_key("any dashboard", "Administrator") as key:
            self.request(headers={"X-Insights-Preview-Key": key})
            self.calls(LIMIT + 1)
        self.request(headers={})
        cancel_queries([])
