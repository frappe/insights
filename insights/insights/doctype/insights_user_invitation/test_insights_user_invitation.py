# Copyright (c) 2024, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt
"""An invitation grants access to Insights. It does not sign anyone in.

Two rules, held together because either alone is incomplete: the key is stored
as a hash, so the stored value is not the credential, and acceptance signs in
only the account it just created.
"""

from unittest.mock import patch
from urllib.parse import quote

import frappe
from frappe.sessions import clear_sessions
from frappe.tests import IntegrationTestCase

from insights.api.user import accept_invitation, invite_users
from insights.tests.factories import create_user, create_user_whose_id_is_not_their_email
from insights.utils import get_app_url


def make_invitation(email):
    """Insert an invitation without needing an outgoing email account."""
    invitation = frappe.new_doc("Insights User Invitation")
    invitation.email = email
    with patch.object(frappe, "sendmail"):
        invitation.insert(ignore_permissions=True)
    return invitation


class TestInvitationKeyIsStoredHashed(IntegrationTestCase):
    # @feature settings.invite-users
    def test_the_key_is_stored_hashed(self):
        from insights.insights.doctype.insights_user_invitation.insights_user_invitation import hash_key

        invitation = make_invitation("hashed-key@example.com")
        stored = frappe.db.get_value("Insights User Invitation", invitation.name, "key")
        self.assertNotEqual(stored, invitation._plain_key)
        self.assertEqual(stored, hash_key(invitation._plain_key))

    # @feature settings.invite-users
    def test_the_invitation_email_includes_the_key(self):
        """The mailed link has to hold the key itself, or nothing can redeem it."""
        with patch.object(frappe, "sendmail") as sendmail:
            invitation = frappe.new_doc("Insights User Invitation")
            invitation.email = "mailed-key@example.com"
            invitation.insert(ignore_permissions=True)

        link = sendmail.call_args.kwargs["args"]["invite_link"]
        self.assertIn(invitation._plain_key, link)
        self.assertNotIn(invitation.key, link)

    # @feature settings.invite-users
    def test_the_stored_value_is_not_the_key(self):
        """What the row holds cannot be redeemed; what was mailed can."""
        from insights.insights.doctype.insights_user_invitation.insights_user_invitation import (
            get_invitation_by_key,
        )

        invitation = make_invitation("inert-key@example.com")
        stored = frappe.db.get_value("Insights User Invitation", invitation.name, "key")
        self.assertIsNone(get_invitation_by_key(stored))
        self.assertEqual(get_invitation_by_key(invitation._plain_key), invitation.name)

    # @feature settings.invite-users
    def test_only_admins_hold_a_grant_on_the_doctype(self):
        """The users screen reads invitations through an admin-only endpoint, so
        no other role needs this doctype."""
        roles = frappe.get_all(
            "DocPerm",
            filters={"parent": "Insights User Invitation", "role": "Insights User"},
            pluck="name",
        )
        self.assertEqual(roles, [])


class TestStandardUsersAreNotInvited(IntegrationTestCase):
    """A standard user's account can't take an invitation, and its address is
    taken, so accepting could neither use nor create an account."""

    def setUp(self):
        self.admin_email = frappe.db.get_value("User", "Administrator", "email")

    # @feature settings.invite-users
    def test_an_invitation_to_a_standard_users_email_is_refused(self):
        with self.assertRaises(frappe.ValidationError):
            make_invitation(self.admin_email)

    # @feature settings.invite-users
    def test_a_batch_with_a_standard_users_email_mails_no_one(self):
        """Each invitation mails its key on insert, so the refusal comes first."""
        with patch.object(frappe, "sendmail") as sendmail, self.assertRaises(frappe.ValidationError):
            invite_users(f"batch-invitee@example.com, {self.admin_email}")
        sendmail.assert_not_called()

    # @feature settings.invite-users
    def test_an_address_a_real_user_shares_with_administrator_is_invited(self):
        """Before frappe#47933 two users can hold one email, Administrator among them."""
        if frappe.get_meta("User").get_field("email").unique:
            self.skipTest("User.email is unique from Frappe v17")
        frappe.db.set_value(
            "User", "Administrator", "email", "boss-invitee@example.com", update_modified=False
        )
        self.addCleanup(
            frappe.db.set_value, "User", "Administrator", "email", self.admin_email, update_modified=False
        )
        create_user("boss-invitee@example.com")

        make_invitation("boss-invitee@example.com")

        self.assertTrue(frappe.db.exists("Insights User Invitation", {"email": "boss-invitee@example.com"}))


class TestInvitationDoesNotAuthenticate(IntegrationTestCase):
    def setUp(self):
        # there is no login manager outside a request, so record the call instead
        self.logged_in_as = []
        frappe.local.login_manager = frappe._dict(login_as=self.logged_in_as.append)
        self.addCleanup(self.drop_login_manager)
        # set for the request accepting runs in; there is none here to reset it
        self.addCleanup(frappe.local.flags.pop, "commit", None)

    def drop_login_manager(self):
        frappe.local.login_manager = None

    def redeem(self, invitation):
        # older rows stored the key itself
        key = getattr(invitation, "_plain_key", invitation.key)
        frappe.local.response = frappe._dict()
        accept_invitation(key=key)
        return frappe.local.response

    # @feature settings.invite-users
    def test_an_existing_account_is_not_signed_in(self):
        """The invitation still applies; the sign-in is left to the account holder.
        It finds the account by its email, since from Frappe v17 the ID is not the
        email (frappe#47933)."""
        accounts = {
            "existing-account@example.com": frappe.db.get_value(
                "User", {"email": "existing-account@example.com"}
            )
            or frappe.get_doc(
                doctype="User",
                email="existing-account@example.com",
                first_name="Existing",
                send_welcome_email=0,
            )
            .insert(ignore_permissions=True)
            .name,
            "existing-random-id@example.com": create_user_whose_id_is_not_their_email(
                "existing-random-id@example.com"
            ),
        }
        users_before = frappe.db.count("User")

        for email, user in accounts.items():
            with self.subTest(email):
                invitation = make_invitation(email)
                response = self.redeem(invitation)

                self.assertEqual(self.logged_in_as, [])
                # the link still ends in Insights: the login page sends them there
                self.assertEqual(response.location, f"/login?redirect-to={quote(get_app_url())}")
                # the invitation still did its job, on the account that holds the email
                self.assertEqual(
                    frappe.db.get_value("Insights User Invitation", invitation.name, "status"), "Accepted"
                )
                self.assertIn("Insights User", frappe.get_roles(user))

        self.assertEqual(frappe.db.count("User"), users_before)

    # @feature settings.invite-users
    def test_a_new_invitee_is_signed_in(self):
        """A new invitee has no password yet, so the link is how they first get in."""
        email = "brand-new-invitee@example.com"
        if user := frappe.db.get_value("User", {"email": email}):
            frappe.delete_doc("User", user, force=True, ignore_permissions=True)

        invitation = make_invitation(email)
        # from Frappe v17 the new account gets a random ID, as on a site (frappe#47933)
        with patch(
            "frappe.core.doctype.user.user.email_as_user_id_in_tests", return_value=False, create=True
        ):
            response = self.redeem(invitation)

        (user,) = self.logged_in_as
        self.assertEqual(frappe.db.get_value("User", user, "email"), email)
        self.assertNotEqual(response.location, "/login")
        self.assertIn("Insights User", frappe.get_roles(user))

    # @feature settings.invite-users
    def test_an_unknown_key_is_refused(self):
        with self.assertRaises(frappe.ValidationError):
            accept_invitation(key="not-a-real-key")


class TestInvitationLinkIsKept(IntegrationTestCase):
    """The mailed link is a GET, and Frappe rolls back a GET request unless the
    endpoint asks it to commit. Only a real request shows what is kept."""

    def open_link(self, email):
        """Invite `email`, open its link as a guest, and return the response."""
        from frappe.tests.test_api import make_request
        from frappe.utils import get_test_client

        invitation = make_invitation(email)
        # the request runs on its own connection, so it sees only what is committed
        frappe.db.commit()  # nosemgrep
        self.addCleanup(self.delete, "Insights User Invitation", invitation.name)

        response = make_request(
            target=get_test_client().get,
            args=(f"/api/method/insights.api.user.accept_invitation?key={invitation._plain_key}",),
            # an IP of its own, so no other run counts against the rate limit
            kwargs={"environ_base": {"REMOTE_ADDR": frappe.generate_hash(length=12)}},
        )
        # start a new transaction, to read what the request committed
        frappe.db.rollback()
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True))
        return response, frappe.db.get_value("Insights User Invitation", invitation.name, "status")

    def delete(self, doctype, name):
        frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

    def delete_user_of(self, email):
        if user := frappe.db.get_value("User", {"email": email}):
            # a new invitee was signed in
            clear_sessions(user, force=True)
            if frappe.db.table_exists("Activity Log"):  # not a framework DocType from Frappe v17
                frappe.db.delete("Activity Log", {"user": user})
            self.delete("User", user)
        # deleting a user keeps its contact
        for contact in frappe.get_all("Contact", filters={"email_id": email}, pluck="name"):
            self.delete("Contact", contact)

    # @feature settings.invite-users
    def test_an_existing_account_keeps_the_access_its_link_grants(self):
        email = "link-existing-account@example.com"
        user = create_user(email)
        frappe.db.commit()  # nosemgrep
        self.addCleanup(self.delete_user_of, email)

        response, status = self.open_link(email)

        self.assertEqual(status, "Accepted")
        self.assertIn("Insights User", frappe.get_roles(user.name))
        self.assertTrue(response.location.startswith("/login"))

    # @feature settings.invite-users
    def test_a_new_invitee_keeps_the_account_its_link_creates(self):
        email = "link-new-invitee@example.com"
        # registered first, so the account goes even when an assertion fails
        self.addCleanup(self.delete_user_of, email)

        response, status = self.open_link(email)
        user = frappe.db.get_value("User", {"email": email})
        self.assertTrue(user)

        self.assertEqual(status, "Accepted")
        self.assertIn("Insights User", frappe.get_roles(user))
        self.assertEqual(response.location, get_app_url())
