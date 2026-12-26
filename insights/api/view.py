# Copyright (c) 2025, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The endpoints of a View of Insights content.

Islands render on desk pages for users who may hold no Insights role, so these
endpoints are `frappe.whitelist(allow_guest=True)`. The permission controller
decides who reads what through `visibility`; there is no role check here. A
guest reads only `Public` content, through the same code path as everyone else.

Every reference goes through `resolve_for_read`. It answers Not Found for a
reference that names nothing, and no access for one the reader may not read.
Nothing below checks the read again.

Responses include only what rendering needs. Operations, SQL and the queries
behind a chart never leave the server: the client names the chart, and the
server decides what runs.
"""

import inspect
from functools import wraps

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from insights.compat import ALLOW_WEBSITE_USER
from insights.insights.doctype.insights_chart_v3.chart_drill import (
    asks_for_rows,
    drill_data,
    drill_rows_export,
    drill_rows_range,
    drill_rows_values,
    stored_drill_dimensions,
)
from insights.insights.doctype.insights_dashboard_v3.insights_dashboard_v3 import (
    can_filter_card,
    card_filter_source,
    filter_default_value,
    route_filters,
)
from insights.not_permitted import answers_refusal
from insights.permission_user import runs_as
from insights.permissions import (
    InsightsPermissions,
    can_copy,
    can_export,
    can_read_rows,
    can_write,
    same_rows_for_every_reader,
)
from insights.preview_key import get_preview_key
from insights.resolver import (
    CHART,
    DASHBOARD,
    dashboard_refusal,
    may_read,
    not_found,
    resolve,
    resolve_for_read,
)

QUERY = "Insights Query v3"


# Frappe v15 and early v16 limit by IP only. A Frappe that old cannot capture a
# whole page either, so there the draw refuses before it starts a browser.
PER_USER = {"user_based": True} if "user_based" in inspect.signature(rate_limit).parameters else {}

# a signed-in reader is one person; a guest's IP may be many
SIGNED_IN_FACTOR = 10


def read_rate_limit(guest_limit: int):
    """Limit a guest to `guest_limit` calls a minute from one IP.

    A signed-in reader gets ten times that, counted per user, because an office
    shares one IP. On a Frappe that counts only by IP they are not counted. Nor
    is the server's own browser drawing a dashboard image, which arrives as
    Guest with a preview key.
    """

    def limit():
        return guest_limit if frappe.session.user == "Guest" else guest_limit * SIGNED_IN_FACTOR

    def decorate(fn):
        limited = rate_limit(limit=limit, seconds=60, **PER_USER)(fn)

        @wraps(limited)
        def wrapper(*args, **kwargs):
            if get_preview_key() or (frappe.session.user != "Guest" and not PER_USER):
                return fn(*args, **kwargs)
            return limited(*args, **kwargs)

        return wrapper

    return decorate


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(120)
@answers_refusal(dict)
def get_dashboard(dashboard: str, surface: str | None = None):
    """A dashboard with what a View needs: its layout, and what the reader may do with it.

    `surface` names the page the View is on, for the `dashboard_viewed` event.

    A dashboard the reader may read, but on which no chart would run for them,
    answers only `not_permitted`, with the doctypes its charts need.
    """
    doc = frappe.get_doc(DASHBOARD, resolve_for_read(DASHBOARD, dashboard))
    # a preview or an image is drawn by a browser, not viewed by a reader
    if not get_preview_key():
        doc.track_view(surface)
    writable = can_write(doc)
    copyable = can_copy(doc)
    items = frappe.parse_json(doc.items) or []

    # Decide once which charts this reader may read, and build everything below
    # from that. A cell whose chart is missing from `charts` renders "Chart not
    # found", which is not a card state. Its docname would also reveal the
    # refused chart: in a standard workbook, a docname is a readable title.
    # `resolve_for_read` alone decides whether a dashboard with no readable
    # chart is refused. It exempts writers.
    charts = charts_on(items)
    readable = {chart.name for chart in charts}

    items = [item for item in items if item.get("type") != "chart" or item.get("chart") in readable]

    return {
        "name": doc.name,
        "route": doc.route,
        "title": doc.title,
        "items": [present_item(item, readable) for item in items],
        # Every chart the dashboard names, presented as `get_chart` presents
        # one. A cell's height comes from its chart's config (a Number card
        # grows with its readings). So the client cannot lay out the grid
        # before it has them, and fetching them per card would reflow the page
        # as each one arrived.
        "charts": [present_chart(chart) for chart in charts],
        "vertical_compact_layout": bool(doc.vertical_compact_layout),
        "can_write": writable,
        "can_copy": copyable,
        # "Edit" opens the Builder on this workbook, and "Duplicate" copies it.
        # It is the only Builder detail here, so only a reader who may use one
        # of them gets it
        "workbook": doc.workbook if writable or copyable else None,
    }


@frappe.whitelist(methods=["POST"], **ALLOW_WEBSITE_USER)
def get_dashboards() -> list[dict]:
    """The dashboards this user may open, by title, as the Dashboards list
    draws its cards: what the app lists for a reader with no Insights role.

    The grants decide, as they do for every View, so an admin gets only what
    was granted to them. They get no workbook, which they cannot open, the
    owner by name only, and not who else may open it.
    """
    from insights.api.dashboards import DASHBOARD_LIST_FIELDS, _enrich_dashboards

    granted = InsightsPermissions().get_granted(DASHBOARD)
    if not granted:
        return []

    dashboards = [
        dashboard
        for dashboard in frappe.get_all(
            DASHBOARD,
            filters={"name": ("in", granted)},
            fields=[*DASHBOARD_LIST_FIELDS, "route"],
            order_by="title asc",
        )
        if may_read(frappe.get_cached_doc(DASHBOARD, dashboard.name))
        and dashboard_refusal(dashboard.name) is None
    ]
    _enrich_dashboards(dashboards)
    for dashboard in dashboards:
        dashboard.pop("owner")
        for field in (
            "workbook",
            "workbook_title",
            "shared_with",
            "shared_with_organization",
            "visible_to_roles",
            "is_public",
            "_liked_by",
        ):
            dashboard.pop(field, None)
    return dashboards


@frappe.whitelist(methods=["GET"], **ALLOW_WEBSITE_USER)
def get_dashboard_preview(dashboard: str):
    """A dashboard's preview image, while every reader sees the same rows on it.

    The file belongs to no document, so this is the only way to it
    (`create_preview_file`). Sharing a dashboard takes its preview away at
    once, here and in the list (`same_rows_for_every_reader`).
    """
    name = resolve_for_read(DASHBOARD, dashboard)
    preview_image = frappe.db.get_value(DASHBOARD, name, "preview_image")
    if not preview_image or name not in same_rows_for_every_reader([name]):
        not_found()

    file = frappe.get_doc("File", {"file_url": preview_image.partition("?")[0], "is_private": 1})
    frappe.response.update(
        type="download",
        display_content_as="inline",
        filename=file.file_name,
        filecontent=file.get_content(),
    )


# POST, as every new endpoint: its CSRF token keeps another site from making a
# signed-in reader's browser start a render here
@frappe.whitelist(methods=["POST"], **ALLOW_WEBSITE_USER)
@rate_limit(limit=10, seconds=60, **PER_USER)
def get_dashboard_image(dashboard: str, filters: dict | str | None = None, width: int = 1280):
    """The whole dashboard as the caller sees it, as a JPEG download.

    It shows the caller's rows, under `filters` (filter values keyed by filter
    name, as a reader sets them), drawn `width` pixels wide. Nothing is stored.
    Each call starts a browser on the server, so it is rate limited.
    """
    width = frappe.utils.cint(width)
    if not MIN_IMAGE_WIDTH <= width <= MAX_IMAGE_WIDTH:
        frappe.throw(_("Width must be between {0} and {1} pixels").format(MIN_IMAGE_WIDTH, MAX_IMAGE_WIDTH))

    doc = frappe.get_doc(DASHBOARD, resolve_for_read(DASHBOARD, dashboard))
    frappe.response.update(
        type="download",
        display_content_as="inline",
        filename=f"{doc.name}.jpg",
        filecontent=doc.draw(frappe.parse_json(filters) or None, width),
        content_type="image/jpeg",
    )


MIN_IMAGE_WIDTH, MAX_IMAGE_WIDTH = 320, 2560


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(120)
def get_chart(chart: str, dashboard: str | None = None):
    """A chart's rendering config. The query behind it stays on the server."""
    doc = frappe.get_doc(CHART, resolve_chart(chart, dashboard))

    return {**present_chart(doc), "can_write": can_write(doc)}


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(600)
@answers_refusal(lambda: {"columns": [], "rows": [], "executed_at": frappe.utils.now()})
def get_chart_data(
    chart: str,
    dashboard: str | None = None,
    filters: dict | None = None,
    card_filters: list | None = None,
    force: bool = False,
    page: int = 1,
    order_by: list | None = None,
):
    """A chart's rows, fetched under the permissions its Run as owner setting selects.

    `filters` is the dashboard filter state, keyed by filter name.
    `card_filters` is the reader's own filter on this card. It names a column
    the card shows, so it exposes nothing the card does not. Pages past the
    first and `order_by`, the reader's own sort, are for readers `can_read_rows`
    allows. Everyone else gets the chart's one page in the chart's own order.

    A chart that reads a table or a permlevel column the reader may not read is
    **Not Permitted**: it does not run, and the answer names the doctypes it
    needs.
    """
    doc, adhoc_filters = routed_chart(chart, dashboard, filters, force=force)

    return chart_answer(doc, adhoc_filters, card_filters, force, page, order_by)


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(120)
def get_chart_count(
    chart: str,
    dashboard: str | None = None,
    filters: dict | None = None,
    card_filters: list | None = None,
    force: bool = False,
):
    """The total number of rows behind the pages of `get_chart_data`, under the same filters.

    For readers `can_read_rows` allows. A refusal raises, because the card asks
    for the count only when its data answer allowed it.
    """
    doc, adhoc_filters = routed_chart(chart, dashboard, filters, force=force)

    return doc.count_rows(adhoc_filters, card_filters, force=force)


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep - a reader stops only their own requests
@read_rate_limit(120)
def cancel_queries(request_ids: list[str] | str):
    """Stop the queries the reader's requests `request_ids` run: the reader left
    the dashboard, changed its filters or reloaded the page.

    The page sends it with `sendBeacon` as it unloads, so the ids may come as a
    JSON string in a form.
    """
    from insights.cancellation import cancel

    cancel(frappe.parse_json(request_ids) or [])


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(30)
def download_chart_rows(
    chart: str,
    dashboard: str | None = None,
    filters: dict | None = None,
    card_filters: list | None = None,
    format: str = "csv",
    order_by: list | None = None,
):
    """Every row behind the pages of `get_chart_data` as a file, under the same filters and sort."""
    doc, adhoc_filters = routed_chart(chart, dashboard, filters)

    return doc.export_rows(format, adhoc_filters, card_filters, order_by)


def chart_answer(
    doc,
    adhoc_filters: dict | None,
    card_filters: list | None,
    force: bool = False,
    page: int = 1,
    order_by: list | None = None,
) -> dict:
    """A saved chart's data, as its reader gets it.

    A chart with a missing required setting returns which one, as the Builder
    shows its author, and runs nothing.
    """
    if errors := doc.setup_errors():
        return {"errors": errors}

    # present the chart before fetching rows. If a query is saved during the
    # fetch, the card keeps the older `modified`, so a drill is refused instead
    # of running on the changed pipeline
    chart = present_chart(doc)
    result = doc.fetch(
        force=force, adhoc_filters=adhoc_filters, card_filters=card_filters, page=page, order_by=order_by
    )
    reads_rows = can_read_rows(doc)

    return {
        # the chart these rows came from. The card renders both together, so
        # its config always matches its rows
        "chart": chart,
        "columns": result["columns"],
        "rows": result["rows"],
        "granularity": result["granularity"],
        # a cell holds only a value, which cannot say it names a document. Every
        # chart is checked, and a chart that groups its rows gets none
        **({"record_links": result["record_links"]} if result.get("record_links") else {}),
        # the series for the sparkline of a Number card with a Period. Other
        # charts omit the key
        **({"sparkline": result["sparkline"]} if result.get("sparkline") else {}),
        **({"comparison_rows": result["comparison_rows"]} if result.get("comparison_rows") else {}),
        # a Table's Total row, where the rows sent do not add up to it
        **({"totals": result["totals"]} if result.get("totals") else {}),
        # which of the reader's permissions narrowed these rows, so the card
        # can say the number is not the total
        **result["scope"],
        # the drill menu opens on a click, so its options come with the card
        # instead of a request while the reader waits. `can_rows` comes with
        # them for the same reason: the menu shows "View rows", and the server
        # decides who may have them
        "drill": {
            "dimensions": stored_drill_dimensions(doc, chart["modified"], force) if reads_rows else [],
            "can_rows": reads_rows,
        },
        "can_filter": can_filter_card(doc.name),
        # whether the reader may page past the saved chart, count its rows and
        # download them. The card shows each control only when it will work;
        # the endpoints still decide
        "can_read_rows": reads_rows,
        "can_export": can_export(doc),
        # the symbol of every currency code in these rows. Codes arrive with
        # the rows, so this is the only source for the client's symbol map,
        # which starts with only the site's own currency
        "currency_symbols": result["currency_symbols"],
        # the date this card's Spans resolved against, so a drill uses the same
        # date as the number
        "read_on": result["read_on"],
        "time_taken": result["time_taken"],
        "executed_at": frappe.utils.now(),
    }


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(120)
@answers_refusal(lambda: {"columns": [], "rows": []})
def get_drill_data(
    chart: str,
    dashboard: str | None = None,
    filters: dict | None = None,
    drill_stack: list | None = None,
    sort: list | None = None,
    find: str | None = None,
    page: int = 1,
    row_filters: list | None = None,
):
    """The data behind a segment of a chart, one drill level at a time.

    `drill_stack` is the reader's path, one level per click. Each level names
    the segment clicked as `segment_filters` (dimension values as (column,
    operator, literal) triples) and an `action`: `{"rows": true}` or
    `{"breakdown": column}`. An action may also name the `measure` clicked and,
    on a breakdown, the `granularity` to group by. Segments accumulate down the
    stack, and the last level's action decides the answer.

    The grain matters even when the reader did not choose it. A click on a
    date group of a breakdown sends only the group's start time. Only the level
    that made the group records its grain, so the client copies the
    `granularity` of each answer back onto its level.

    The request names only the chart. The server derives the chart's
    operations again, cuts them before the aggregation step, and refuses any
    column that is not on the surface under it. So the request cannot widen
    what a chart exposes.

    The answer says how to render it: `ordered`, whether the rows have an order
    of their own rather than a ranking, and `granularity`, the grain they were
    grouped by. So the client never infers either from a column type.

    The server reads a rows level as the reader asked, because the pipeline
    never leaves the server. `row_filters` are the reader's own filters on the
    rows, as (column, operator, value) triples on the surface. `sort` names
    surface columns and their directions, the first one primary. `find` is one
    term, matched across the surface's text and number columns. `page` is the
    page to return, at the page size `total_row_count` is counted for. All four
    apply to the same cut, so a filter narrows the total as well as the page. A
    breakdown level ignores them.

    A rows level also says whether this reader may download the cut, so the
    dialog shows the control only when it will work.

    A refusal is a normal answer here. `DrillLevelData` includes
    `not_permitted`, and `DrillDialog` renders it as a card renders a Not
    Permitted chart. So the level says the reader may not read the rows,
    instead of showing a Retry that cannot succeed.
    """
    check_can_drill()

    doc, adhoc_filters = routed_chart(chart, dashboard, filters, drill_stack=drill_stack)

    answer = drill_data(
        doc,
        drill_stack,
        adhoc_filters=adhoc_filters,
        sort=sort,
        find=find,
        page=page,
        row_filters=row_filters,
    )
    if asks_for_rows(drill_stack):
        answer["can_export"] = can_export(doc)

    return answer


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(30)
def download_drill_rows(
    chart: str,
    dashboard: str | None = None,
    filters: dict | None = None,
    drill_stack: list | None = None,
    sort: list | None = None,
    find: str | None = None,
    format: str = "csv",
    row_filters: list | None = None,
):
    """The rows behind a segment as a file, with the reader's own filters, sort and find.

    The same cut that `get_drill_data` returns a page of, in full up to the
    download row limit. The request includes no more than that one does: the
    chart, the segments, and how to read them.
    """
    doc, adhoc_filters = routed_chart(chart, dashboard, filters, drill_stack=drill_stack)
    if not can_export(doc):
        frappe.throw(_("You are not allowed to download data"), exc=frappe.PermissionError)

    return drill_rows_export(
        doc,
        drill_stack,
        adhoc_filters=adhoc_filters,
        sort=sort,
        find=find,
        format=format,
        row_filters=row_filters,
    )


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(120)
@answers_refusal(list)
def get_drill_rows_values(
    chart: str,
    column: str,
    drill_stack: list | None = None,
    dashboard: str | None = None,
    filters: dict | None = None,
    row_filters: list | None = None,
    search_term: str | None = None,
    granularity: str | None = None,
):
    """The values listed by the reader's own filter on a rows level.

    Checked and limited like the level itself. Only a column of the chart's
    surface is allowed, and the values come from the cut the reader is reading,
    not from the table under it.
    """
    check_can_drill()

    doc, adhoc_filters = routed_chart(chart, dashboard, filters, drill_stack=drill_stack)

    return drill_rows_values(
        doc,
        drill_stack,
        column,
        search_term=search_term,
        adhoc_filters=adhoc_filters,
        row_filters=row_filters,
        granularity=granularity,
    )


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(120)
@answers_refusal(lambda: None)
def get_drill_rows_range(
    chart: str,
    column: str,
    drill_stack: list | None = None,
    dashboard: str | None = None,
    filters: dict | None = None,
    row_filters: list | None = None,
):
    """The range shown by a number filter on a rows level, limited like its values."""
    check_can_drill()

    doc, adhoc_filters = routed_chart(chart, dashboard, filters, drill_stack=drill_stack)

    return drill_rows_range(
        doc,
        drill_stack,
        column,
        adhoc_filters=adhoc_filters,
        row_filters=row_filters,
    )


def check_can_drill():
    """Refuse a guest the drill behind a chart they can see.

    A public chart shows only its saved data. Letting anonymous readers read
    the rows behind it must be a deliberate decision, not a side effect of the
    dashboard's visibility.
    """
    if frappe.session.user == "Guest":
        frappe.throw(_("Sign in to see what is behind this chart"), exc=frappe.PermissionError)


def routed_chart(
    chart: str,
    dashboard: str | None,
    filters: dict | None,
    force: bool = False,
    drill_stack: list | None = None,
):
    """The chart a reference names, as the dashboard shows it, and the dashboard
    filter state routed to it.

    A Number card that states no Period reads the dashboard's span as its own
    (`take_dashboard_period`), and an `auto` date axis takes the grain that
    fits the span under those filters (`take_auto_grain`), so every reader below
    gets that config. A drill keeps the grain the card was drawn at, which its
    levels carry as `drawn_grain`.
    """
    doc = frappe.get_doc(CHART, resolve_chart(chart, dashboard))
    adhoc_filters = doc.take_dashboard_period(routed_filters(doc.name, dashboard, filters))
    drawn = next((level.get("drawn_grain") for level in drill_stack or [] if level.get("drawn_grain")), None)
    doc.take_auto_grain(adhoc_filters, force=force, drawn=drawn)
    return doc, adhoc_filters


def routed_filters(chart: str, dashboard: str | None, filters: dict | None) -> dict | None:
    """Dashboard filter state, routed to the queries behind one card.

    The filter links name queries and columns, which a View never receives. So
    a View sends filter state by filter name, and this side turns it into
    filters a query can run.

    A dashboard routes only the charts on it. A filter's links are not checked
    on save, so a filter on the caller's own dashboard could name any chart and
    any column of its query.

    `chart` is the name `resolve_chart(chart, dashboard)` returned, so the
    reader may read the dashboard and the chart is on it. Checking that again
    would run the dashboard's refusal check twice more for one card.
    """
    if not dashboard:
        return None

    items = frappe.db.get_value(DASHBOARD, resolve(DASHBOARD, dashboard), "items")
    return route_filters(items, chart, filters)


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(120)
@answers_refusal(list)
def get_filter_values(
    dashboard: str,
    filter_name: str,
    search_term: str | None = None,
    filters: dict | None = None,
    granularity: str | None = None,
):
    """The values a filter on this dashboard lists, or with `granularity` the
    periods it lists.

    The View names the filter. The column behind it is looked up here, because
    the link that names it never leaves the server. The lookup runs under the
    permissions of the chart the filter is linked to, so it lists only values
    that user may see.

    `filters` is the current state of the other filters, keyed by filter name,
    the same shape `routed_filters` takes. It goes through `route_filters` too,
    without this filter itself. Narrowing a filter's values by its own current
    value would make picking a second value impossible.

    Each value comes as `{"value", "state"}`: `possible` when the other
    filters leave rows for it, `excluded` when they leave none. A reader still
    sees what the other filters rule out, and may pick it. Periods come as
    plain values, narrowed by the other filters.
    """
    doc = frappe.get_doc(DASHBOARD, resolve_for_read(DASHBOARD, dashboard))

    def values(chart, query, column):
        adhoc_filters = route_filters(doc.items, chart, filters, exclude_filter=filter_name)
        if granularity:
            return query.distinct_column_values(column, adhoc_filters=adhoc_filters, granularity=granularity)
        return query.column_value_states(column, search_term=search_term, adhoc_filters=adhoc_filters)

    return doc.lookup_filter(filter_name, values, missing=not_found)


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(120)
@answers_refusal(lambda: None)
def get_filter_range(dashboard: str, filter_name: str, filters: dict | None = None):
    """The range a filter on this dashboard shows.

    Looked up and routed like `get_filter_values`, because a picker's preset
    ranges and its list of values describe the same rows.
    """
    doc = frappe.get_doc(DASHBOARD, resolve_for_read(DASHBOARD, dashboard))

    def column_range(chart, query, column):
        adhoc_filters = route_filters(doc.items, chart, filters, exclude_filter=filter_name)
        return query.column_range(column, adhoc_filters=adhoc_filters)

    return doc.lookup_filter(filter_name, column_range, missing=not_found)


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(120)
@answers_refusal(list)
def get_card_values(
    chart: str,
    column: str,
    dashboard: str | None = None,
    search_term: str | None = None,
    granularity: str | None = None,
):
    """The values listed by the reader's own filter on one card.

    Only a column the card shows is allowed. A column with no source column (a
    measure, or a column a pivot made) lists nothing. The card's own filters
    narrow the list, so it lists only what the card shows.
    """
    source = card_source(chart, dashboard, column)
    if not source:
        return []
    doc, query, column_name, card_filters = source

    with runs_as(doc):
        return frappe.get_cached_doc(QUERY, query).distinct_column_values(
            column_name, search_term=search_term, adhoc_filters=card_filters, granularity=granularity
        )


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep - resolve_for_read lets a guest read Public content only  # fmt: skip
@read_rate_limit(120)
@answers_refusal(lambda: None)
def get_card_range(chart: str, column: str, dashboard: str | None = None):
    """The range shown by the reader's own filter on one card, narrowed like `get_card_values`."""
    source = card_source(chart, dashboard, column)
    if not source:
        return None
    doc, query, column_name, card_filters = source

    with runs_as(doc):
        return frappe.get_cached_doc(QUERY, query).column_range(column_name, adhoc_filters=card_filters)


def card_source(chart: str, dashboard: str | None, column: str):
    """The chart of a card filter, and the query and column the filter applies to.

    None when the column has no values to list. A column the card does not
    show is Not Found.
    """
    doc = frappe.get_doc(CHART, resolve_chart(chart, dashboard))
    query, column_name, _, card_filters = card_filter_source(doc.name, column)
    if not query:
        not_found()
    if not column_name:
        return None
    return doc, query, column_name, card_filters


def resolve_chart(chart: str, dashboard: str | None) -> str:
    """The chart a reference names, if the user may read it.

    A chart on a dashboard is read through the dashboard's visibility: the
    controller grants the dashboard's level to its charts, so the read check
    below is enough. The dashboard must resolve first, and the chart must be on
    it. A chart that is not on it is Not Found there.
    """
    if not dashboard:
        return resolve_for_read(CHART, chart)

    dashboard_name = resolve_for_read(DASHBOARD, dashboard)
    name = resolve(CHART, chart)
    if not name or not is_on_dashboard(name, dashboard_name):
        not_found()

    return resolve_for_read(CHART, name)


def is_on_dashboard(chart: str, dashboard: str) -> bool:
    items = frappe.parse_json(frappe.db.get_value(DASHBOARD, dashboard, "items") or "[]")
    return any(item.get("type") == "chart" and item.get("chart") == chart for item in items)


def present_item(item: dict, readable: set[str]) -> dict:
    """One dashboard item, reduced to what a View renders.

    `readable` holds the charts this reader may read, decided in
    `get_dashboard`. A name outside it is refused content, and a docname
    reveals content as much as a title does.
    """
    presented = {
        "type": item.get("type"),
        "layout": item.get("layout"),
        # the author's layouts for narrower grids. Most items have none: the
        # client derives a missing breakpoint from the widest layout, because
        # only the client knows the width
        "layouts": item.get("layouts") or {},
    }

    if item.get("type") == "chart":
        presented["chart"] = item.get("chart")
        # the `id` of the Number chart reading this cell shows. A chart has
        # several readings and a cell shows one, so only the cell records which
        presented["reading"] = item.get("reading")
    elif item.get("type") == "text":
        presented["text"] = item.get("text")
    elif item.get("type") == "filter":
        # `links` stays on the server: it names the query and column a filter
        # applies to, and the server routes filters. Which cards a filter
        # changes is presentation: it decides what refetches and which empty
        # card can blame a filter. So only the chart names are sent.
        presented.update(
            {
                "filter_name": item.get("filter_name"),
                "filter_type": item.get("filter_type"),
                "icon": item.get("icon"),
                "default_operator": item.get("default_operator"),
                "default_value": filter_default_value(item),
                "charts": [
                    chart for chart, link in (item.get("links") or {}).items() if link and chart in readable
                ],
            }
        )

    return presented


def charts_on(items: list[dict]) -> list:
    """Every chart on the dashboard that this reader may read, once each, in order.

    The controller grants the dashboard's level to its charts, but the level
    does not decide alone. A User Permission that limits the reader to one
    query refuses a chart on another. `resolve_chart` asks `may_read` for the
    same chart moments later. Asking it here too keeps a chart's title and
    config from reaching a reader whose card would then be refused.

    A cell whose chart was deleted is left out too. That is a stale layout, not
    a refused read.
    """
    named = dict.fromkeys(item.get("chart") for item in items if item.get("type") == "chart")
    return [
        doc
        for doc in (
            frappe.get_cached_doc(CHART, name) for name in named if name and frappe.db.exists(CHART, name)
        )
        if may_read(doc)
    ]


def present_chart(doc) -> dict:
    """A chart, reduced to what its card needs. The query behind it stays here."""
    return {
        "name": doc.name,
        "title": doc.title,
        "description": doc.description,
        "info": doc.info,
        "chart_type": doc.chart_type,
        "config": present_config(doc.config),
        # a drill sends it back, and is refused once the chart or a query it
        # reads has changed
        "modified": doc.last_modified(),
    }


def present_config(config) -> dict:
    """The chart config without its filters, which describe the data and not the rendering."""
    config = frappe.parse_json(config or "{}")
    config.pop("filters", None)
    return config
