# Copyright (c) 2023, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
import asyncio
import html
import re
from datetime import datetime

import frappe
import pandas as pd
import requests
import telegram
from croniter import croniter
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html, get_url, validate_email_address
from frappe.utils.data import get_datetime, get_datetime_str, now_datetime

from insights.http import post_to_public_url, validate_public_url
from insights.insights.doctype.insights_data_source_v3.ibis_utils import FRAPPE_ERRORS
from insights.insights.doctype.insights_data_source_v3.insights_data_source_v3 import (
    db_connections,
)
from insights.permission_user import get_permission_user, may_run_as, permission_user
from insights.permissions import workbook_of
from insights.utils import deep_convert_dict_to_dict

# The payload is a contract with somebody else's code. Version it, so it can
# change without breaking every receiver that already parses it.
WEBHOOK_PAYLOAD_VERSION = 1

# A query with no ceiling on its rows must not become a mail or a POST with no
# ceiling on its body. `count` still reports the real total.
ALERT_MAX_ROWS = 100

# A line holding only this marker ends one message of the rendered text and
# starts the next. A webhook sends the first as the post and the rest as its
# thread. An HTML comment, so a channel or receiver without threads shows nothing.
THREAD_MARKER = re.compile(r"^[ \t]*<!--\s*thread\s*-->[ \t]*$", re.MULTILINE)

# The template reads a message query as `queries.<alias>`.
ALIAS = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class SendRefused(frappe.PermissionError):
    """The user an alert runs as may not send it. A scheduled run then disables the alert."""


class CronUnreadable(frappe.ValidationError):
    """The alert's cron is not one the scheduler can read. A scheduled run then disables the alert."""


CRON_OF_FREQUENCY = {
    "Monthly": "0 0 1 * *",
    "Weekly": "0 0 * * 0",
    "Daily": "0 0 * * *",
    "Hourly": "0 * * * *",
}


class InsightsAlert(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.types import DF

        from insights.insights.doctype.insights_alert_query.insights_alert_query import InsightsAlertQuery

        channel: DF.Literal["Email", "Telegram", "Webhook"]
        condition: DF.Code
        cron_format: DF.Data | None
        custom_condition: DF.Check
        disabled: DF.Check
        frequency: DF.Literal["Hourly", "Daily", "Weekly", "Monthly", "Cron"]
        last_execution: DF.Datetime | None
        message: DF.MarkdownEditor | None
        permission_user: DF.Link | None
        queries: DF.Table[InsightsAlertQuery]
        query: DF.Link
        recipients: DF.SmallText | None
        telegram_chat_id: DF.Data | None
        title: DF.Data
        webhook_token: DF.Password | None
        webhook_url: DF.Data | None
    # end: auto-generated types

    def as_dict(self, *args, **kwargs):
        d = super().as_dict(*args, **kwargs)
        d.permission_user_name = self.permission_user and frappe.utils.get_fullname(self.permission_user)
        return d

    def validate(self):
        self.check_trusted_code()
        # the form hides the field off Cron, so a cron left behind would run unseen
        if self.frequency != "Cron":
            self.cron_format = None
        if self.disabled:
            return

        self.cron()

        if self.query:
            self.has_query_permission()
            self.check_message_queries()

        if self.channel == "Email":
            self.get_recipients()

        if self.channel == "Webhook":
            self.validate_webhook()

        try:
            self.evaluate_condition()
        except FRAPPE_ERRORS:
            # the engine told its cause and the expression already
            raise
        except Exception as e:
            frappe.throw(html.escape(f"{type(e).__name__}: {e}. Expression: {self.condition}", quote=False))

        self.set_permission_user()

    def set_permission_user(self):
        """Whoever enables the alert is who it runs as.

        The scheduler runs as Administrator, which passes every gate, and
        `validate` sees the query as it is at save. So the owner could point the
        query at a table they cannot read and have the next tick mail the rows
        out. Recording a user here moves the check to send time: the query runs
        under this user whatever it was changed to say.

        Only the enable transition writes it. Anyone with write on the alert's
        query may save the alert, so re-reading it on every save would let an
        edit as small as a title change hand the alert somebody else's row
        access, and mail the result to the list the alert already had.

        `permission_user` is permlevel 1 so no client can write it. Frappe
        resets permlevel fields before it runs `validate`, so this assignment is
        the one that lands.
        """
        if self.is_new() or self.has_value_changed("disabled"):
            self.permission_user = frappe.session.user

    def validate_webhook(self):
        if not self.webhook_url:
            frappe.throw(_("Webhook URL is required for a webhook alert"))
        # Only what the URL says, not where it resolves. Resolving here would
        # put a name lookup inside the save transaction and still prove nothing
        # about send time. "Send test" is the button that answers that.
        validate_public_url(self.webhook_url)

    def has_query_permission(self):
        """Whether the user this alert runs as may read its query.

        Checked on save for whoever saves, and on every send for whoever enabled
        it. A share revoked or access lowered since the save must stop the next mail.
        """
        from insights.permissions import can_read_referenced_query

        if not can_read_referenced_query(self.query):
            frappe.throw(_("You do not have permission to access this query"), frappe.PermissionError)

    def check_message_queries(self, sending=False):
        """Each message query is checked as the alert's own query is, and must be
        in the alert's workbook, which `may_run_as` checks the sender against.

        A sender must also be allowed to download its rows, which the send posts.
        """
        from insights.permissions import can_export, can_read_referenced_query

        workbook = workbook_of(self)
        aliases = set()
        for row in self.queries:
            if not ALIAS.fullmatch(row.alias or ""):
                frappe.throw(
                    _(
                        "{0} cannot name a message query. Use letters, digits and underscores, and do not start with a digit."
                    ).format(escape_html(row.alias or ""))
                )
            # `queries.items` would read the dict's method, not the query
            if hasattr(frappe._dict, row.alias):
                frappe.throw(_("{0} cannot name a message query. Choose another name.").format(row.alias))
            if row.alias in aliases:
                frappe.throw(_("Two message queries are named {0}").format(row.alias))
            aliases.add(row.alias)
            if not row.query:
                frappe.throw(_("Select a query for the message query {0}").format(row.alias))

            query = frappe.get_doc("Insights Query v3", row.query)
            if query.workbook != workbook:
                frappe.throw(
                    _("The message query {0} is not in this alert's workbook").format(
                        escape_html(query.title)
                    )
                )
            if not can_read_referenced_query(query.name):
                frappe.throw(
                    _("You do not have permission to access the message query {0}").format(
                        escape_html(query.title)
                    ),
                    frappe.PermissionError,
                )
            if sending and not can_export(query):
                frappe.throw(
                    _(
                        "You may not download the rows of the message query {0}, so you may not send them."
                    ).format(escape_html(query.title)),
                    SendRefused,
                )

    def check_sender_may_download(self):
        """A send mails the query's rows, so whoever sends it by hand must be
        allowed to download them. The scheduler's session is Administrator, so a
        scheduled run is not checked here, and alerts already running keep running."""
        from insights.permissions import can_export

        if not can_export(frappe.get_doc("Insights Query v3", self.query)):
            frappe.throw(_("You may not download this query's rows, so you may not send them."), SendRefused)

    @frappe.whitelist(methods=["POST"])
    def send_alert(self, force: bool = False):
        # Sending mails the author's recipients, so read access is not enough,
        # and `run_doc_method` and the desk form check only read. Check the user
        # the alert runs as, because the scheduler's session is Administrator.
        # Check the document, not its name: an unsaved alert has no row to load,
        # so its query's workbook decides.
        runs_as = get_permission_user()
        if not may_run_as(self.doctype, self, runs_as):
            if not frappe.db.get_value("User", runs_as, "enabled"):
                frappe.throw(
                    _("{0}, who this alert runs as, is disabled.").format(frappe.utils.get_fullname(runs_as)),
                    SendRefused,
                )
            workbook = workbook_of(self)
            frappe.throw(
                _("{0}, who this alert runs as, may not edit the workbook {1}.").format(
                    frappe.utils.get_fullname(runs_as),
                    frappe.db.get_value("Insights Workbook", workbook, "title") or workbook,
                ),
                SendRefused,
            )
        self.has_query_permission()
        self.check_sender_may_download()
        self.check_message_queries(sending=True)

        result = self.run_query(force)
        if not result.condition_met and not force:
            # Ran, so not due again until the next window. Otherwise every
            # four-minute tick runs the query again.
            self.db_set("last_execution", now_datetime(), update_modified=False)
            return

        # Built once: a webhook alert sends the rendered message and the rows behind it.
        context = self.get_message_context(result, self.run_message_queries())
        parts = self.render_message(context)
        message = self.format_message(parts)

        if self.channel == "Email":
            self.send_email_alert(message)
        if self.channel == "Telegram":
            self.send_telegram_alert(message)
        if self.channel == "Webhook":
            self.send_webhook_alert(message, context, parts)

        self.db_set("last_execution", now_datetime(), update_modified=False)

    def send_telegram_alert(self, message):
        tg = TelegramAlert(self.telegram_chat_id)
        tg.send(message)

    def send_webhook_alert(self, message, context, parts=None):
        """POST the alert to the configured endpoint. The token, when there is
        one, travels in an Authorization header rather than the URI, which would
        put it in the receiver's access logs. Without a token no header is sent:
        Frappe reads any bearer token as OAuth, so a receiver that authenticates
        by its secret URL, like Raven's incoming webhook, would answer 401.

        A message split by thread markers posts its first part as `content` and
        the rest as `thread`, and the receiver must confirm the thread."""
        thread = parts[1:] if parts else []
        payload = {
            "version": WEBHOOK_PAYLOAD_VERSION,
            "event": "insights_alert",
            "message": message,
            # the same text under the key Raven's incoming webhook reads
            "content": message,
            "context": {
                "alert": context["alert"]["title"],
                "query": context["query"]["title"],
                "count": context["count"],
                "rows": context["rows"][:ALERT_MAX_ROWS],
                "truncated": context["count"] > ALERT_MAX_ROWS,
                "triggered_at": get_datetime_str(now_datetime()),
            },
        }
        if thread:
            payload["content"] = parts[0]
            payload["thread"] = thread

        headers = {"Content-Type": "application/json"}
        if self.webhook_token:
            headers["Authorization"] = f"Bearer {self.get_password('webhook_token')}"

        try:
            # frappe.as_json, not requests' json=: query rows hold datetimes
            # and Decimals that the plain encoder refuses.
            response = post_to_public_url(
                self.webhook_url,
                data=frappe.as_json(payload),
                headers=headers,
            )
            response.raise_for_status()
        except requests.HTTPError as e:
            refusal = _("The webhook at {0} returned {1}").format(self.webhook_url, e.response.status_code)
            if thread:
                # A receiver refuses a thread it cannot post, such as one too long, and says why.
                refusal += ": " + escape_html(e.response.text[:500])
            frappe.throw(refusal)
        except requests.RequestException as e:
            # No log_error here: `send_alerts` logs, and the interactive caller
            # reads the message. An OutboundRequestRefused already says what it
            # refused, so it goes up untouched.
            frappe.throw(
                _("Could not deliver the alert to {0} ({1})").format(self.webhook_url, type(e).__name__)
            )

        if thread:
            check_thread_posted(response, len(thread))

    def get_author_email(self):
        """The reply-to address, or None. A mail without a reply-to is better than no mail."""
        return email_of(self.owner)

    def send_email_alert(self, message):
        """Mail the alert, marked as one.

        The body is written by whoever owns the alert and leaves on the site's
        default outgoing account, so the mail names the alert that produced it
        and answers to its author rather than to the site.
        """
        frappe.sendmail(
            recipients=self.get_recipients(),
            subject=f"Insights Alert: {self.title}",
            message=message,
            reply_to=self.get_author_email(),
            now=True,
        )

    def check_trusted_code(self):
        """Compare the condition with the stored alert's, not with the one the last
        save saw. A send runs the condition from the request body, saved or not."""
        from insights.permissions import check_trusted_code_author

        stored = frappe.db.get_value(self.doctype, self.name, "condition") if self.name else None
        check_trusted_code_author([(self.title, {"expression": self.condition}, {"expression": stored})])

    def evaluate_condition(self):
        self.check_trusted_code()
        doc = frappe.get_doc("Insights Query v3", self.query)
        with db_connections():
            return doc.evaluate_alert_expression(self.condition)

    def evaluate_message(self, context):
        return self.format_message(self.render_message(context))

    def render_message(self, context) -> list[str]:
        """The rendered message, split at its thread markers."""
        rows_pattern = r"{{\s*rows\s*}}"
        message_md = re.sub(rows_pattern, "{{ datatable }}", self.message)
        return split_thread(render_template_restricted(message_md, context))

    def format_message(self, parts):
        """One message for the channel, without the thread markers."""
        message_md = "\n\n".join(parts)
        # A webhook consumer wants the text, not the styled email body.
        if self.channel in ("Telegram", "Webhook"):
            return message_md

        message_html = frappe.utils.md_to_html(message_md)
        return frappe.render_template(  # nosemgrep - the template is a file in this app
            "insights/templates/alert.html",
            context=frappe._dict(
                message=message_html,
                # The template renders without autoescaping, so a value
                # interpolated into it is escaped here.
                alert=escape_html(self.title),
                author=escape_html(self.get_author_email() or self.owner),
                site_url=get_url(allow_header_override=False),
            ),
        )

    def run_query(self, force: bool = False):
        """Whether the condition is met, the count, and the rows when the alert
        sends: when the condition is met, or `force`. Read fresh: a cached page
        and a cached count expire at different times, so they may not match the
        condition or each other."""
        self.check_trusted_code()
        doc = frappe.get_doc("Insights Query v3", self.query)
        with db_connections():
            result = doc.execute_for_alert(self.condition, ALERT_MAX_ROWS, rows_when_unmet=force)
        result.query_title = doc.title
        return result

    def run_message_queries(self):
        """What the template reads as `queries.<alias>`: each message query's
        rows and how many, from one statement each.

        A message query must fit in `ALERT_MAX_ROWS`. Past it the send fails:
        a message that counts or sums a cut list would post a wrong number.
        """
        queries = {}
        with db_connections():
            for row in self.queries:
                doc = frappe.get_doc("Insights Query v3", row.query)
                rows = doc.execute_rows_for_alert(ALERT_MAX_ROWS + 1)
                if len(rows) > ALERT_MAX_ROWS:
                    frappe.throw(
                        _("The message query {0} returns more than {1} rows. Summarize it to fewer.").format(
                            escape_html(doc.title), ALERT_MAX_ROWS
                        )
                    )
                queries[row.alias] = {"title": doc.title, "rows": rows, "count": len(rows)}
        return queries

    def get_message_context(self, result=None, queries=None):
        result = result or self.run_query(force=True)
        queries = self.run_message_queries() if queries is None else queries
        rows, count = result.rows, result.count

        datatable = pd.DataFrame(rows).to_html(index=False)
        if count > len(rows):
            datatable += "<p>{}</p>".format(_("The first {0} of {1} rows").format(len(rows), count))
        datatable = f"<div class='datatable-container'>{datatable}</div>"
        context = deep_convert_dict_to_dict(
            {
                "rows": rows,
                "count": count,
                "query": {
                    "title": result.query_title,
                },
                "alert": {
                    "title": self.title,
                },
                "datatable": datatable,
            }
        )
        # Plain dicts, not `frappe._dict`: a name with no query must fail the
        # send, not print None into the message.
        context["queries"] = {
            alias: {**query, "rows": deep_convert_dict_to_dict(query["rows"])}
            for alias, query in queries.items()
        }
        return context

    def get_recipients(self):
        """The addresses this alert mails.

        Read at save as well as at send. `send_alerts` turns a send-time error
        into an Error Log entry and marks the alert as run, so an address
        checked only at send fails where nobody is looking.
        """
        recipients = [address.strip() for address in (self.recipients or "").split(",") if address.strip()]
        if not recipients:
            frappe.throw(_("An email alert needs at least one recipient"))

        for recipient in recipients:
            if not validate_email_address(recipient):
                frappe.throw(_("{0} is not a valid email address").format(recipient))

        return recipients

    @property
    def next_execution(self):
        try:
            return get_datetime_str(self.get_next_execution())
        except CronUnreadable:
            return None  # nosemgrep - read whenever the document is, so the form still opens to fix the cron

    def cron(self):
        if self.frequency != "Cron":
            return CRON_OF_FREQUENCY[self.frequency]
        if not croniter.is_valid(self.cron_format or ""):
            frappe.throw(
                _(
                    "{0} is not a cron the scheduler can read. Write five fields: minute, hour, day, month, weekday."
                ).format(self.cron_format),
                CronUnreadable,
            )
        return self.cron_format

    def get_next_execution(self):
        start_time = get_datetime(self.last_execution or datetime(2000, 1, 1))
        return croniter(self.cron(), start_time).get_next(datetime)

    def is_event_due(self):
        # read first, so an alert that never ran stops on an unreadable cron too
        next_execution = self.get_next_execution()
        return not self.last_execution or next_execution <= now_datetime()

    @frappe.whitelist(methods=["POST"])
    def test_alert(self):
        self.send_alert(force=True)


def split_thread(text: str) -> list[str]:
    """The text before the first thread marker, then the text after each.

    Without a marker the text is left as it is. With one, each part is trimmed,
    and an empty part is dropped, as a receiver would drop an empty message.
    """
    if not THREAD_MARKER.search(text):
        return [text]
    return [part.strip() for part in THREAD_MARKER.split(text) if part.strip()] or [""]


def check_thread_posted(response, sent: int):
    """Refuse a send whose receiver did not say it posted the whole thread.

    A receiver that does not read `thread`, such as a Raven without threads,
    posts the first message, drops the rest, and answers as it always does.
    Raven answers `{"message_id", "thread_messages"}` when it posts a thread.
    """
    try:
        body = response.json()
    except ValueError:
        body = None
    posted = body.get("thread_messages") if isinstance(body, dict) else None
    if posted != sent:
        frappe.throw(
            _(
                "The webhook did not confirm the thread: it was sent {0} thread messages and confirmed {1}."
            ).format(sent, posted if isinstance(posted, int) else 0)
        )


def send_alerts():
    alerts = frappe.get_all("Insights Alert", filters={"disabled": 0}, fields=["name", "permission_user"])
    for alert in alerts:
        # Handling a failed run also writes and commits. If that fails, the
        # alerts after it must still run in this window.
        try:
            run_alert(alert)
        except Exception:
            frappe.db.rollback()
            frappe.log_error(title=f"Failed to record the failed run of alert: {alert.name}")


def run_alert(alert):
    try:
        alert_doc = frappe.get_cached_doc("Insights Alert", alert.name)
        if alert_doc.is_event_due():
            # Committed before the query runs. A job killed for running too
            # long skips every handler below, and the alert would stay due,
            # running the same long query on every tick.
            alert_doc.db_set("last_execution", now_datetime(), update_modified=False)
            frappe.db.commit()  # nosemgrep
            # the scheduler runs as Administrator, so without this the alert
            # would read every row of every table it names
            with permission_user(alert.permission_user):
                alert_doc.send_alert()
        frappe.db.commit()
    except (SendRefused, CronUnreadable) as refusal:
        frappe.db.rollback()
        stop(alert.name, str(refusal))
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title=f"Failed to send alert: {alert.name}")
        record_execution(alert.name)
        tell_owner_it_failed(alert.name)


def record_execution(name: str):
    """Mark an alert as run, whether or not it delivered.

    `last_execution` is the cron's start point, so leaving it unset after a
    failure makes the alert due again on the next four-minute tick. A webhook
    pointed at an endpoint that is down would be retried forever, several
    hundred times a day, against somebody else's server. The alert ran. The
    next attempt belongs in the next scheduled window.

    This runs after the rollback above, so it needs its own commit.
    """
    frappe.db.set_value("Insights Alert", name, "last_execution", now_datetime(), update_modified=False)
    # The caller rolled back the failed alert. Without a commit of its own this
    # write goes out with the next one, or with nothing at all.
    frappe.db.commit()  # nosemgrep


def stop(name: str, cause: str):
    """Disable an alert that its enabler may no longer send, and tell the workbook's owner why.

    Every later window would fail the same way. So it stays disabled until
    someone enables it, and that person becomes the user it runs as. The
    alert's owner is often the enabler, who may be disabled or removed, so the
    workbook's owner gets the mail.
    """
    frappe.db.set_value("Insights Alert", name, "disabled", 1)
    # the caller rolled back, so this write needs a commit of its own
    frappe.db.commit()  # nosemgrep

    try:
        alert = frappe.get_doc("Insights Alert", name)
        owner = email_of(frappe.db.get_value("Insights Workbook", workbook_of(alert), "owner"))
        if not owner:
            return
        frappe.sendmail(
            recipients=[owner],
            subject=_("Insights Alert stopped: {0}").format(alert.title),
            message=_(
                "The alert {0} has stopped and is now disabled. {1} Enable it again to run it as yourself."
            ).format(escape_html(alert.title), escape_html(cause)),
            now=True,
        )
    except Exception:
        frappe.log_error(title=f"Failed to tell the workbook owner that alert {name} stopped")


def email_of(user: str | None) -> str | None:
    """The address a mail to `user` reaches.

    A User name is an email address for an account created from an invite, and
    the literal "Administrator" for the admin. `sendmail` refuses an address it
    cannot parse, so an unresolved user gets None and the mail still sends.
    """
    email = user and frappe.db.get_value("User", user, "email")
    return email if email and validate_email_address(email) else None


def tell_owner_it_failed(name: str):
    """Mail the alert's owner that a scheduled run failed.

    Nobody watches a scheduled run. An alert that stops sending looks the same
    as one whose condition was never met. The next attempt is the next
    scheduled window, so this sends at most one mail per window.

    The mail says that the run failed, not why. The scheduler's session is
    Administrator, so the error was written for someone who may configure the
    data source. A driver error names the host and the account. The error
    stays in the Error Log.
    """
    try:
        alert = frappe.get_doc("Insights Alert", name)
        owner = alert.get_author_email()
        if not owner:
            return
        frappe.sendmail(
            recipients=[owner],
            subject=_("Insights Alert failed: {0}").format(alert.title),
            message=_(
                "The alert {0} could not run. It will try again at its next scheduled time. Ask your administrator for the error."
            ).format(escape_html(alert.title)),
            now=True,
        )
    except Exception:
        frappe.log_error(title=f"Failed to tell the owner of alert {name} that it failed")


class TelegramAlert:
    def __init__(self, chat_id):
        self.token = frappe.get_single("Insights Settings").get_password("telegram_api_token")
        if not self.token:
            frappe.throw("Telegram Bot Token not set in Insights Settings")

        self.chat_id = chat_id

    def send(self, message):
        try:
            return asyncio.run(self.send_message(message[:4096]))
        except Exception:
            frappe.log_error("Telegram Bot Error")
            raise

    async def send_message(self, text):
        async with telegram.Bot(token=self.token) as bot:
            return await bot.send_message(chat_id=self.chat_id, text=text)


def render_template_restricted(template: str, context: dict) -> str:
    """Render a Jinja template with a restricted sandbox environment.

    Only allows access to explicitly passed context variables and basic filters.
    Does not expose frappe utilities or other globals.

    Uses the same sandboxed environment as frappe.render_template but without
    the get_safe_globals() that would expose frappe internals.
    """
    try:
        from frappe.utils.jinja import _get_jenv

        base_jenv = _get_jenv()
        jenv = base_jenv.overlay()
        jenv.filters = base_jenv.filters.copy()

    except ImportError:
        # fallback for v15
        from frappe.utils.jinja import get_jenv

        jenv = get_jenv()

    compiled_template = jenv.from_string(template)
    return compiled_template.render(context)
