"""A guest's dashboard reads are rate limited by IP. A signed-in reader's are
counted per user, at a higher limit, because an office shares one IP. The
server's own image browser is not counted."""

import ast
import unittest
from pathlib import Path

import frappe
from frappe.tests import UnitTestCase
from werkzeug.test import EnvironBuilder

import insights
from insights.api.view import PER_USER, SIGNED_IN_FACTOR, cancel_queries
from insights.preview_key import generate_preview_key
from insights.tests.base import InsightsIntegrationTestCase

LIMIT = 120  # cancel_queries' limit for a guest

RATE_LIMITS = {"rate_limit", "read_rate_limit"}
# cheap, and read by every page
UNLIMITED = {"get_site_info", "get_translations"}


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
    def test_a_signed_in_reader_does_not_spend_the_guests_limit(self):
        frappe.set_user("Administrator")
        self.calls(LIMIT + 1)
        frappe.set_user("Guest")
        cancel_queries([])

    @unittest.skipUnless(PER_USER, "this Frappe counts only by IP, so a signed-in reader is not counted")
    # @feature shared.guest-rate-limit
    def test_a_signed_in_reader_is_limited_per_user_at_a_higher_limit(self):
        user = "test-rate-limit-" + frappe.generate_hash(length=8)  # a counter of its own
        frappe.set_user("Administrator")
        frappe.session.user = user
        self.calls(LIMIT * SIGNED_IN_FACTOR)
        frappe.local.request_ip = frappe.generate_hash(length=12)  # another IP, the same user
        with self.assertRaises(frappe.RateLimitExceededError):
            cancel_queries([])

    # @feature shared.guest-rate-limit
    def test_the_image_browser_is_not_counted(self):
        frappe.set_user("Guest")
        with generate_preview_key("any dashboard", "Administrator") as key:
            self.request(headers={"X-Insights-Preview-Key": key})
            self.calls(LIMIT + 1)
        self.request(headers={})
        cancel_queries([])


def decorator_name(decorator):
    node = decorator.func if isinstance(decorator, ast.Call) else decorator
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", None)


def guest_endpoints():
    """Every `allow_guest=True` function in the app, with its decorator names and whitelist keywords."""
    root = Path(insights.__file__).parent
    for path in sorted(root.rglob("*.py")):
        if "tests" in path.parts or "allow_guest" not in (source := path.read_text()):
            continue
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.FunctionDef):
                continue
            names = {decorator_name(d) for d in node.decorator_list}
            whitelist = next((d for d in node.decorator_list if decorator_name(d) == "whitelist"), None)
            keywords = {k.arg: k.value for k in getattr(whitelist, "keywords", [])}
            if getattr(keywords.get("allow_guest"), "value", False):
                yield f"{path.relative_to(root)}:{node.lineno} {node.name}", node.name, names, keywords


class GuestEndpointsAreBounded(UnitTestCase):
    # @feature shared.guest-rate-limit
    def test_every_guest_endpoint_declares_methods_and_a_rate_limit(self):
        """A new guest endpoint names its HTTP methods and is rate limited, or is listed in `UNLIMITED`."""
        problems, found = [], set()
        for where, name, decorators, keywords in guest_endpoints():
            found.add(name)
            if "methods" not in keywords:
                problems.append(f"{where}: declares no methods")
            if name not in UNLIMITED and not decorators & RATE_LIMITS:
                problems.append(f"{where}: has no rate limit")

        self.assertIn("get_chart_data", found)
        self.assertEqual(problems, [])
