# Copyright (c) 2025, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The operations a chart runs, derived from its config.

A chart is a source query plus a shape: which columns group it, which measures
it plots, how it is sorted. That shape used to be turned into operations by the
browser and parked in a second query document, so a chart only had rows after
somebody opened it in the builder. Here the shape is turned into operations
wherever the chart runs, from the config alone.

The output is `source + config filters + the chart's own summarize/pivot +
order-by`, in that order. Dashboard filter state is not part of it. It arrives
as the `adhoc_filters` argument of execution and is applied to the query it
names. A span a dashboard lends a Number card with no Period of its own
(`dashboard_period`) is written into the config before derivation, so
derivation still reads the config alone.

A span number card also derives a second list, `sparkline_operations`. It
answers how the number moved rather than what the number is, and the two
questions cannot share one summarize.

Nothing here reads the database or a document: it is a function of chart type,
source query name and config, so the same three inputs always give the same
operations.
"""

import copy
import datetime
import json
import math
import secrets

from frappe import _
from frappe.utils import add_to_date, get_datetime

from insights.insights.doctype.insights_chart_v3.chart_grain import AUTO, derived_grain, timed_grain
from insights.insights.doctype.insights_data_source_v3.ibis_utils import (
    parse_bare_date,
    parse_bare_minute,
    sanitize_name,
)
from insights.insights.query_builders.sql_functions import (
    get_fiscal_period,
    parse_time_span,
    read_timespan,
    resolve_instants,
    span_unit,
)

AXIS_CHARTS = ("Bar", "Line", "Row")
CHART_TYPES = (
    "Number",
    *AXIS_CHARTS,
    "Donut",
    "Funnel",
    "Table",
    "Map",
    "Bubble",
    "Sankey",
    "Heatmap",
)

DEFAULT_MAX_COLUMN_VALUES = 10

# how many points an `auto` axis is cut into at most, over the stretch the reader
# asked for: the stretch the chart's filters bound (`bounded_span`), or the span
# of its rows when they bound none. A month at day is 31 and a quarter at day
# is 92, so a month reads daily, a quarter weekly (14) and a year weekly (53).
# A card a few hundred pixels wide still has room between 60 bars
AUTO_AXIS_POINTS = 60

# a window a reader wrote in minutes or hours (`timed_rule`) is one they watch
# closely, such as an incident, so it reads by the minute up to three hours:
# 180 minutes and the one a window starting partway through a minute spills
# into. Past that it reads by the hour, and past what hours fit it falls back
# to `AUTO_AXIS_POINTS`. Day spans keep that rule, so no existing chart moves
TIMED_AXIS_POINTS = 181
TIMED_GRAINS = ("minute", "hour")

# the grain an `auto` axis groups by when nothing resolved it: a reader that
# builds the pipeline without running it, such as a check of a chart's sorts.
# It is the grain a new date axis defaulted to before `auto` existed, and a
# time of day has no month
UNRESOLVED_AUTO_GRAINS = {"Date": "month", "Datetime": "month", "Time": "hour"}

# A dimension that has an order of its own is plotted in that order. One that
# has none is left in the order the result arrived in. Dates and times are
# the ordered ones.
ORDERED_TYPES = ("Date", "Datetime", "Time")


def derive_operations(chart_type: str, query: str, config: dict | None) -> list[dict]:
    """The operations JSON this chart executes.

    Call `config_errors` first. Every slot below is read for what it names, so a
    config that has not passed those checks either renders the wrong thing or is
    not a shape this can read at all.
    """
    config = _config_for_derivation(config, chart_type)

    operations = [_source(query)]
    _add_filters(operations, config)
    _add_chart_operation(operations, chart_type, config)
    _add_axis_time_order(operations, chart_type, config)
    _add_order_by_from_config(operations, config)
    _add_period_order(operations, chart_type, config)
    return operations


def sparkline_grain(chart_type: str, config: dict | None) -> str | None:
    """The grain a card's sparkline cuts its span by, or nothing when it plots none.

    One predicate for the whole question, so a reader of a card's height and the
    deriver of its series cannot disagree about whether there is a series. Only a
    span needs it: a grain card already returns one row per period, so its own
    readings are the series.
    """
    if chart_type != "Number":
        return None

    config = _config_for_derivation(config, chart_type)
    if not config.get("sparkline"):
        return None

    if not (config.get("date_column") or {}).get("column_name"):
        return None
    if not _named_measures(config.get("number_columns")):
        return None

    return SPARKLINE_GRAINS.get(_span_unit(_period(config).get("span")))


def sparkline_operations(chart_type: str, query: str, config: dict | None) -> list[dict]:
    """The operations a span card's sparkline runs, empty when it needs none.

    A span card returns one row per span, so the rows behind the number plot a
    two-point line. The series is a second question, how the number moved
    inside the span, and it is asked as a second query.

    Nothing new derives it. Inside one span a finer grain *is* the breakdown, so
    this is the shape an axis chart already derives: the configured span's
    filter, a summarize one grain finer, and an ascending sort. The comparison
    span is left out, because it is not part of what the card plots.

    Adding the card's own rows up into a series was the alternative. It is
    silently wrong for every measure that does not add up (an average, a count
    distinct, a percent), so the series is asked for rather than reconstructed.
    """
    grain = sparkline_grain(chart_type, config)
    if not grain:
        return []

    config = _config_for_derivation(config, chart_type)
    date_column = config.get("date_column") or {}
    window = _period(config)
    measures = _named_measures(config.get("number_columns"))

    operations = [_source(query)]
    _add_filters(operations, config)
    operations.append(
        {
            "type": "filter_group",
            "logical_operator": "And",
            "filters": [_within(date_column, _timespan(window, None))],
        }
    )
    # the readings alone: a target and a comparison are read off the card's own
    # row, and no sparkline is plotted behind either
    operations.append(_summarize(measures=measures, dimensions=[{**date_column, "granularity": grain}]))
    _add_order_by(operations, result_column(date_column), "asc")

    return operations


def totals_operations(
    chart_type: str, query: str, config: dict | None, card_filter: dict | None = None
) -> list[dict]:
    """A Table's measures over all its rows at once, for its Total row.

    Two groups' averages do not average, and two ratios do not add, so the total
    of such a column is the measure run again with the row dimensions left out.
    A pivot keeps its columns: each one has a total of its own. Empty when the
    chart shows no Total row.

    `card_filter` is the reader's filter on the card, which narrows the grouped
    rows. A rule on a row dimension keeps the same rows before the grouping as
    after it, so it moves there. Any other rule reads the grouped result, which
    a total never makes, so there is no total then.
    """
    config = _config_for_derivation(config, chart_type)
    measures = _named_measures(config.get("values"))
    if chart_type != "Table" or not config.get("show_column_totals") or not measures:
        return []

    operations = [_source(query)]
    _add_filters(operations, config)
    if card_filter:
        sources = {
            result_column(row): row["column_name"]
            for row in _named_dimensions(config.get("rows"))
            if not row.get("granularity")
        }
        rules = []
        for rule in card_filter["filters"]:
            source = sources.get((rule.get("column") or {}).get("column_name"))
            value = rule.get("value")
            # a value that names a column names one of the result, not of the source
            if not source or (isinstance(value, dict) and value.get("column_name")):
                return []
            rules.append({**rule, "column": {"type": "column", "column_name": source}})
        operations.append({**card_filter, "filters": rules})

    _add_table_operation(operations, {**config, "rows": []})
    return operations


def column_granularity(operations: list[dict]) -> dict:
    """The grain each date column was grouped by, so a client can format it.

    The grain lives in the summarize or pivot operation. A viewer never receives
    the operation itself, so this map is what it gets instead, one grain per column.
    """
    granularity = {}
    for operation in operations:
        if operation.get("type") == "summarize":
            dimensions = operation.get("dimensions") or []
        elif operation.get("type") == "pivot_wider":
            dimensions = operation.get("rows") or []
        else:
            continue

        for dimension in dimensions:
            if dimension.get("granularity"):
                granularity[result_column(dimension)] = dimension["granularity"]

    return granularity


def auto_axis(chart_type: str, config: dict | None) -> dict | None:
    """The date x axis of an axis chart left at the `auto` grain, or nothing.

    The grain follows the span the chart is read over, so it is resolved where
    the chart runs with its dashboard's filters (`InsightsChartv3.take_auto_grain`)
    and written into the config before derivation reads it.
    """
    if chart_type not in AXIS_CHARTS:
        return None

    dimension = ((config or {}).get("x_axis") or {}).get("dimension") or {}
    if dimension.get("granularity") != AUTO or not dimension.get("column_name"):
        return None

    return dimension


def config_errors(chart_type: str, query: str, config: dict | None) -> list[str]:
    """Why this chart cannot be rendered, empty when it can.

    Everything a shape needs to name a column: no query, no chart type, a slot
    holding something that names nothing, or a slot the chart type reads and the
    config leaves empty.
    """
    errors = []

    if not query:
        errors.append(_("Query is required"))
    if not chart_type:
        errors.append(_("Chart type is required"))
    if chart_type not in CHART_TYPES:
        errors.append(_("Invalid chart type: {0}").format(chart_type))

    # a slot of the wrong kind is read no further: every check below reads slots
    # for what they name, which is only possible once they are the right kind
    malformed = _malformed_slots(config, chart_type)
    if malformed:
        return errors + malformed

    config = _config_for_derivation(config, chart_type)

    if chart_type in AXIS_CHARTS:
        x_axis = config.get("x_axis") or {}
        dimension = x_axis.get("dimension") or {}
        split_by = (config.get("split_by") or {}).get("dimension") or {}
        if not dimension.get("column_name"):
            errors.append(_("X-axis is required"))
        if dimension.get("column_name") and dimension.get("column_name") == split_by.get("column_name"):
            errors.append(_("X-axis and Split by cannot be the same"))

    if chart_type == "Number":
        if not _named_measures(config.get("number_columns")):
            errors.append(_("Number column is required"))
        errors += _window_errors(config)
        errors += _measure_name_errors(config)

    if chart_type == "Donut":
        if not (config.get("label_column") or {}).get("column_name"):
            errors.append(_("Label column is required"))
        if not (config.get("value_column") or {}).get("measure_name"):
            errors.append(_("Value column is required"))

    if chart_type == "Funnel":
        # measures mode needs one measure, grouped mode needs a label and a value
        has_measures = any((m or {}).get("measure_name") for m in config.get("measures") or [])
        has_label = (config.get("label_column") or {}).get("column_name")
        has_value = (config.get("value_column") or {}).get("measure_name")
        if not has_measures and not (has_label and has_value):
            errors.append(_("Add a measure, or set a label and value column"))

    if chart_type == "Table":
        if not _named_dimensions(config.get("rows")):
            errors.append(_("Rows are required"))

    if chart_type == "Map":
        if not (config.get("location_column") or {}).get("column_name"):
            errors.append(_("Location column is required"))
        if not (config.get("value_column") or {}).get("measure_name"):
            errors.append(_("Value column is required"))

    if chart_type == "Bubble":
        if not (config.get("xAxis") or {}).get("measure_name"):
            errors.append(_("X-axis is required"))
        if not (config.get("yAxis") or {}).get("measure_name"):
            errors.append(_("Y-axis is required"))

    if chart_type == "Sankey":
        source_column = config.get("source_column") or {}
        target_column = config.get("target_column") or {}
        if not source_column.get("column_name"):
            errors.append(_("Source column is required"))
        if not target_column.get("column_name"):
            errors.append(_("Target column is required"))
        if source_column.get("column_name") and source_column.get("column_name") == target_column.get(
            "column_name"
        ):
            errors.append(_("Source and target cannot be the same"))
        if not (config.get("value_column") or {}).get("measure_name"):
            errors.append(_("Value column is required"))

    if chart_type == "Heatmap":
        x_column = config.get("x_column") or {}
        y_column = config.get("y_column") or {}
        if not x_column.get("column_name"):
            errors.append(_("X-axis is required"))
        if not y_column.get("column_name"):
            errors.append(_("Y-axis is required"))
        if x_column.get("column_name") and x_column.get("column_name") == y_column.get("column_name"):
            errors.append(_("X-axis and Y-axis cannot be the same"))
        if not (config.get("value_column") or {}).get("measure_name"):
            errors.append(_("Value column is required"))

    return errors


def _period(config: dict) -> dict:
    """The period a card reads, from whichever shape wrote it.

    A period names one grouping: a `span` filters to a stretch of the calendar
    and groups by which stretch a row fell in, a `grain` filters nothing and
    groups by the grain. Before this field existed, a granularity on the date
    column did what a grain does, so it is lifted here rather than branched on
    twice.
    """
    window = config.get("window") or {}
    if window.get("span") or window.get("grain"):
        return window

    grain = (config.get("date_column") or {}).get("granularity")
    return {"grain": grain} if grain else {}


def dashboard_period(
    chart_type: str, query: str, config: dict | None, adhoc_filters: dict | None
) -> tuple[dict | None, dict | None]:
    """The Period a dashboard lends a card that states none, and the filters left
    once the card has taken it.

    A `within` filter on the card's date column names a span, which is what a
    Period is. Left as a row filter it would drop the comparison spans, so the
    card reads it as its Period instead, and the filter no longer applies to it.
    Only a lone filter on that column is lent: any other filter there would cut
    the comparison spans again.
    """
    if chart_type != "Number" or not adhoc_filters or _malformed_slots(config, chart_type):
        return None, adhoc_filters

    config = _config_for_derivation(config, chart_type)
    column_name = (config.get("date_column") or {}).get("column_name")
    if _period(config) or not column_name:
        return None, adhoc_filters

    group = adhoc_filters.get(query) or {}
    on_column = [
        rule
        for rule in group.get("filters") or []
        if (rule.get("column") or {}).get("column_name") == column_name
    ]
    if len(on_column) != 1 or on_column[0].get("operator") != "within":
        return None, adhoc_filters

    span = on_column[0]
    window = _span_of(span.get("value"))
    if not window or _window_errors({**config, "window": window}):
        return None, adhoc_filters

    rest = [rule for rule in group["filters"] if rule is not span]
    adhoc_filters = {key: value for key, value in adhoc_filters.items() if key != query}
    if rest:
        adhoc_filters[query] = {**group, "filters": rest}

    return window, adhoc_filters or None


def _span_of(value) -> dict | None:
    """The Period a `within` value names, in the shapes a dashboard filter writes it."""
    if isinstance(value, list):
        value = " ".join(str(word) for word in value)
    if isinstance(value, str):
        value = {"span": value}
    if not isinstance(value, dict) or value.get("shift") or not _span_unit(value.get("span")):
        return None

    return {key: value[key] for key in ("span", "anchor") if value.get(key)}


# the steps of a source query a filter on a column still holds through: each
# leaves the column's rows as they are, or names the columns it leaves. Any
# other step can make the column a different one from the column filtered
KEEP_COLUMNS = ("filter", "filter_group", "order_by", "limit", "select", "remove")
# the steps that keep every column but the one they name
NAME_A_COLUMN = ("mutate", "sql_column", "rename", "cast")


def bounded_span(
    query: str,
    query_operations: list[dict] | None,
    config: dict | None,
    adhoc_filters: dict | None,
    column: dict,
) -> tuple[datetime.datetime, datetime.datetime] | None:
    """The stretch of `column` the filters on a chart let through, when they
    bound both ends of it, or nothing.

    Three sets of filters reach the rows a chart groups: the dashboard's, routed
    to the chart's query; the chart's own; and the source query's filter steps,
    read only back to the last step that could redefine the column. Where they
    agree the rows must lie in a stretch, that is the stretch the reader asked
    for, and an `auto` axis is cut to fit it without reading the rows.
    The end is exclusive.
    """
    if column.get("type") not in ("Date", "Datetime"):
        return None

    start, end = None, None
    for rule in _bounding_rules(query, query_operations, config, adhoc_filters, column):
        first, last = _rule_bounds(rule.get("operator"), rule.get("value"))
        if first is not None:
            start = first if start is None else max(start, first)
        if last is not None:
            end = last if end is None else min(end, last)

    if start is None or end is None:
        return None
    return start, max(start, end)


def bounded_grain(
    query: str,
    query_operations: list[dict] | None,
    config: dict | None,
    adhoc_filters: dict | None,
    column: dict,
    grains: dict,
) -> tuple[str | None, bool]:
    """The grain an `auto` axis on `column` reads at, from the stretch its
    filters bound (`bounded_span`), or nothing when they bound none, and
    whether it was cut at `TIMED_AXIS_POINTS`.

    A stretch some rule wrote in minutes or hours (`timed_rule`) reads at
    `TIMED_AXIS_POINTS` while a minute or an hour fits it; any other at
    `AUTO_AXIS_POINTS`.
    """
    span = bounded_span(query, query_operations, config, adhoc_filters, column)
    if not span:
        return None, False
    seconds = (span[1] - span[0]).total_seconds()
    rules = _bounding_rules(query, query_operations, config, adhoc_filters, column)
    if any(timed_rule(rule.get("operator"), rule.get("value")) for rule in rules):
        grain = timed_grain(grains, seconds, TIMED_GRAINS, TIMED_AXIS_POINTS)
        if grain:
            return grain, True
    return derived_grain(grains, seconds, AUTO_AXIS_POINTS), False


def timed_rule(operator: str, value) -> bool:
    """A rule written finer than a day: a span of minutes or hours, or a range
    between two times written to the minute, as a Datetime filter sends them."""
    if operator == "within":
        try:
            return bool(parse_time_span(read_timespan(value)[0]))
        except Exception:
            return False  # nosemgrep - a span that does not read is no time span
    if operator == "between" and isinstance(value, list | tuple) and len(value) == 2:
        return all(isinstance(v, str) and parse_bare_minute(v) for v in value)
    return False


def _bounding_rules(query, query_operations, config, adhoc_filters, column):
    """The And rules on `column` that cut a stretch of it, from the three sets
    of filters `bounded_span` reads."""
    if column.get("type") not in ("Date", "Datetime"):
        return

    name = column["name"]
    groups = [(adhoc_filters or {}).get(query), (config or {}).get("filters")]
    groups += _steps_since_defined(query_operations or [], name)

    for rule in _and_rules(groups):
        if (rule.get("column") or {}).get("column_name") != name:
            continue
        if _rule_bounds(rule.get("operator"), rule.get("value")):
            yield rule


def _steps_since_defined(operations: list[dict], name: str) -> list[dict]:
    """The filter steps of a query that apply to the column it ends with."""
    steps = []
    for step in reversed(operations):
        kind = step.get("type")
        if kind in NAME_A_COLUMN:
            # the engine names a column as `sanitize_name` writes it, so
            # "Posting Date" lands on `posting_date`
            named = {step.get("new_name"), (step.get("column") or {}).get("column_name")}
            if sanitize_name(name) in {sanitize_name(n) for n in named if n}:
                break
        elif kind not in KEEP_COLUMNS:
            break
        if kind in ("filter", "filter_group"):
            steps.append(step)
    return steps


def _and_rules(groups):
    """The rules every row must pass: a lone filter, or the rules of an And
    group. An Or group bounds nothing on its own, so it is skipped whole."""
    for group in groups:
        if not group:
            continue
        if group.get("type") != "filter_group" and "filters" not in group:
            yield group
            continue
        rules = group.get("filters") or []
        if group.get("logical_operator", "And") == "And" or len(rules) == 1:
            yield from rules


def _rule_bounds(operator: str, value):
    """The (start, end) one rule cuts, either open as None, or nothing for a
    rule that bounds no stretch. A bare date names a whole day, as the engine
    reads it (`DAY_OPERATORS`)."""
    if operator == "within":
        try:
            return resolve_instants(value)
        except Exception:
            return None  # nosemgrep - a span that does not resolve bounds nothing; the rows are read instead

    if operator == "between":
        if not isinstance(value, list | tuple) or len(value) != 2:
            return None
        first, last = _instant(value[0]), _instant(value[1])
        if not first or not last:
            return None
        return first[0], last[1]

    day = _instant(value)
    if not day:
        return None
    start, end = day
    return {
        "=": (start, end),
        ">=": (start, None),
        ">": (end, None),
        "<=": (None, end),
        "<": (None, start),
    }.get(operator)


def _instant(value) -> tuple[datetime.datetime, datetime.datetime] | None:
    """The stretch a filter value names: a whole day for a bare date, one
    moment for a timestamp, nothing for a value that is not a date."""
    if isinstance(value, dict | list) or not value:
        return None
    if isinstance(value, datetime.datetime):
        return value, value
    day = value if isinstance(value, datetime.date) else parse_bare_date(value)
    if day:
        return _midnight(day), _midnight(day) + datetime.timedelta(days=1)
    minute = parse_bare_minute(value)
    if minute:
        return minute, minute + datetime.timedelta(minutes=1)
    try:
        moment = datetime.datetime.fromisoformat(str(value))
    except ValueError:
        return None  # nosemgrep - a value that is no date bounds nothing
    moment = moment.replace(tzinfo=None)
    return moment, moment


def _midnight(day) -> datetime.datetime:
    return datetime.datetime.combine(day, datetime.time.min)


def _window_errors(config: dict) -> list[str]:
    """Why a card with a period cannot be derived, empty when it can.

    Derivation falls back to its ungrouped shape for a period it cannot read.
    That shows a number over all time under the period's own title, which is a
    wrong reading nothing else reports.
    """
    if not _period(config):
        return []

    date_column = config.get("date_column") or {}
    if not date_column.get("column_name"):
        return [_("Date column is required to read a period")]

    # a time of day falls on no calendar: MariaDB reads a span over one as the
    # whole table, and DuckDB refuses to cast it
    if date_column.get("data_type") == "Time":
        return [_("A period needs a Date or Datetime column, not a Time column")]

    return []


def _add_chart_operation(operations: list[dict], chart_type: str, config: dict):
    if chart_type in AXIS_CHARTS:
        _add_axis_operation(operations, config)
    elif chart_type == "Number":
        _add_number_operation(operations, config)
    elif chart_type == "Donut":
        _add_donut_operation(operations, config)
    elif chart_type == "Funnel":
        _add_funnel_operation(operations, config)
    elif chart_type == "Table":
        _add_table_operation(operations, config)
    elif chart_type == "Map":
        _add_map_operation(operations, config)
    elif chart_type == "Bubble":
        _add_bubble_operation(operations, config)
    elif chart_type == "Sankey":
        _add_sankey_operation(operations, config)
    elif chart_type == "Heatmap":
        _add_heatmap_operation(operations, config)


def _add_axis_operation(operations: list[dict], config: dict):
    series = (config.get("y_axis") or {}).get("series") or []
    values = _named_measures(s.get("measure") for s in series) or [count_of_rows()]

    x_dimension = (config.get("x_axis") or {}).get("dimension") or {}
    if x_dimension.get("granularity") == AUTO:
        grain = UNRESOLVED_AUTO_GRAINS.get(x_dimension.get("data_type"), "month")
        x_dimension = {**x_dimension, "granularity": grain}
    split_by = (config.get("split_by") or {}).get("dimension") or {}

    if split_by.get("column_name"):
        # A split fans every measure out into one column per split value, which
        # is a value per mark rather than per category. A tooltip measure has no
        # such shape, so it is left out rather than pivoted into one.
        operations.append(
            _pivot_wider(
                rows=[x_dimension],
                columns=[split_by],
                values=values,
                max_column_values=(config.get("split_by") or {}).get("max_split_values")
                or DEFAULT_MAX_COLUMN_VALUES,
            )
        )
        return

    # Tooltip measures go into the same summarize, so they arrive as one more value
    # per plotted row. They are named apart from the plotted ones only by the
    # config, which is what keeps them out of the chart.
    #
    # A name already plotted is dropped: two measures under one alias is one
    # column, and the chart would lose the series to the tooltip.
    plotted = {m["measure_name"] for m in values}
    tooltip = [
        m
        for m in _named_measures((config.get("tooltip") or {}).get("measures") or [])
        if m["measure_name"] not in plotted
    ]
    operations.append(_summarize(measures=values + tooltip, dimensions=[x_dimension]))


def _add_number_operation(operations: list[dict], config: dict):
    """One row per period, oldest last.

    Every shape here agrees on where the reading is: the last row. What differs
    is how the rows are cut, and a card with no period is cut into one.
    """
    date_column = config.get("date_column") or {}
    window = _period(config)

    if not date_column.get("column_name"):
        operations.append(_summarize(measures=_number_measures(config), dimensions=[]))
        return

    if window.get("span"):
        _add_window_operations(operations, config, window, date_column)
        return

    if window.get("grain"):
        # A grain filters nothing: the card reads the newest period the data has,
        # and the period one grain before it is what a `previous` comparison
        # reads. That is the shape a date dimension already groups by, so the
        # grain goes on the dimension.
        #
        # Which order the periods come back in is `_add_period_order`'s, once
        # the author's own sorts are in.
        date_column = {**date_column, "granularity": window["grain"]}
        operations.append(_summarize(measures=_number_measures(config), dimensions=[date_column]))
        return

    # No period, so no grouping. The date column is the sparkline's axis here, not
    # something the reading is cut by.
    operations.append(_summarize(measures=_number_measures(config), dimensions=[]))


def _add_period_order(operations: list[dict], chart_type: str, config: dict):
    """A card reads the periods its own sort puts within reach, whatever else it is sorted by.

    Both shapes read one row: a grain card the newest period, a span card the
    newest span. A grain card is fetched newest first, because a grain filters
    nothing: a daily card over a year has more periods than a page holds, and
    the two the card reads have to be on the first one. The page is turned back
    over before anybody reads it (see `reads_newest_first`). A span filters, so
    its spans are the only rows there are and they come back oldest first,
    which is where every reader looks for the reading.

    Either way the sort is the card's and not the author's to move: it is
    applied after the config's own sorts and it replaces any the author put on
    the same column. It goes last because the engine ranks by the last sort
    first, and an author sorting the card by a measure must not decide which
    period it reads.
    """
    column_name, direction = _period_order(chart_type, config)
    _add_order_by(operations, column_name, direction)


def _period_order(chart_type: str, config: dict) -> tuple[str, str]:
    """The sort a card puts on its own periods: the column they come back under
    and the direction, both empty for every other chart.

    One function for both shapes, so a card cannot have two sorts on one column.
    """
    date_column = config.get("date_column") or {}
    if chart_type != "Number" or not date_column.get("column_name"):
        return "", ""

    period = _period(config)
    if period.get("span"):
        return result_column(date_column), "asc"
    if period.get("grain"):
        return result_column(date_column), "desc"

    return "", ""


def reads_newest_first(chart_type: str, config: dict | None) -> bool:
    """Whether this card's rows come back newest first.

    Only the grain card. It filters nothing, so its periods can run past a page,
    and the page it is read off has to be the newest one. Every reader takes the
    reading off the last row, so those rows are reversed once they are fetched.

    Every grain card, because the sort that puts them that way is the card's
    own: `_add_period_order` runs after the author's sorts and outranks them.
    """
    if chart_type != "Number":
        return False

    return _period_order(chart_type, _config_for_derivation(config, chart_type))[1] == "desc"


def _add_window_operations(operations: list[dict], config: dict, window: dict, date_column: dict):
    """One row per span, ordered by `_add_period_order` once the author's own sorts are in.

    The card reads the last row. Which of the earlier rows a reading is measured
    against is answered by `comparison_timespans` and not by counting back, so
    two readings comparing against different spans each read their own.

    The dimension is the span itself, not the unit it names. A span of several
    periods grouped by its unit comes back as one row per period, and the card
    reads the newest period as if it were the whole span.

    The spans stay unresolved. Both the filter and the dimension keep the
    span, and the engine turns it into dates while it runs, where the clock and
    the fiscal calendar already are. A span resolved here would derive
    different operations tomorrow.
    """
    windows = [_timespan(window, None)]
    windows += [_timespan(window, shift) for shift in _comparison_shifts(config, window["span"])]

    filters = [_within(date_column, timespan) for timespan in windows]
    operations.append({"type": "filter_group", "logical_operator": "Or", "filters": filters})

    dimension = {**date_column, "windows": windows}
    # a span groups by itself, so a grain the config holds for the card
    # without a span says nothing here and would be formatted as if it did
    dimension.pop("granularity", None)
    operations.append(_summarize(measures=_number_measures(config), dimensions=[dimension]))


# The grain a sparkline cuts its span by: one below the unit the span names. A
# day-long span is left out. Its finer grains are clock grains, and a day of
# hours is a different chart from a period of periods.
SPARKLINE_GRAINS = {
    "week": "day",
    "month": "day",
    "quarter": "month",
    "year": "month",
    "fiscal year": "month",
    "fiscal quarter": "month",
}


def _span_unit(span: str | None) -> str:
    """The unit a span names, read by the grammar that owns it.

    The unit is in the string and the dates are not, so reading it here leaves
    derivation pure: the span stays unresolved.
    """
    return span_unit(span) if span else ""


def _span_periods(span: str) -> int:
    """How many whole periods a span covers, which is how far back the one
    before it sits. Only a run of periods covers more than one.

    A forward run counts the same. "next 3 months" covers three, so the period
    before it is three back. One back is a span that overlaps the card's own.
    """
    text = span.lower().strip()
    include_current = "(include current)" in text
    text = text.replace("(include current)", "").strip()
    if not (text.startswith("last ") or text.startswith("next ")):
        return 1

    words = text.split(" ")
    count = int(words[1]) if len(words) > 1 and words[1].isdigit() else 1
    return max(1, count) + (1 if include_current else 0)


def comparison_sources(chart_type: str, config: dict | None) -> list[str]:
    """The comparisons this card's readings ask, once each, in the order asked."""
    if chart_type != "Number":
        return []

    config = _config_for_derivation(config, chart_type)
    sources = []
    for options in config.get("number_column_options") or []:
        source = ((options or {}).get("comparison") or {}).get("source")
        if source and source not in sources:
            sources.append(source)
    return sources


def comparison_timespans(chart_type: str, config: dict | None) -> dict[str, dict]:
    """The stretch each comparison reads, keyed by the source that asks for it.

    A card fetches one stretch per distinct comparison and gets one row each,
    which is what a reading is measured against. Which row is which is a
    question of dates, and dates are what a span does not have, so the caller
    resolves these against the rows rather than the browser counting back from
    the end. A stretch with no data returns no row at all.

    Empty for a grain period: it filters nothing and every period it has is
    already a row.
    """
    if chart_type != "Number":
        return {}

    config = _config_for_derivation(config, chart_type)
    window = _period(config)
    if not window.get("span"):
        return {}

    timespans = {}
    for source in comparison_sources(chart_type, config):
        shift = _comparison_shift({"source": source}, window["span"])
        if shift:
            timespans[source] = _timespan(window, shift)

    return timespans


def plotted_measures(chart_type: str, config: dict | None) -> list[dict]:
    """The measures a card plots, which is fewer than a Number card summarizes.

    A target that names a Measure reads it off the card's own row and never
    plots it, so a surface asking what the card shows wants the readings alone. Every other chart type plots every measure it names, and
    says so by answering with nothing for this question.
    """
    if chart_type != "Number":
        return []

    return _named_measures(_config_for_derivation(config, chart_type).get("number_columns"))


def period_column(chart_type: str, config: dict | None) -> str:
    """The result column a card's periods come back under."""
    if chart_type != "Number":
        return ""
    config = _config_for_derivation(config, chart_type)
    return result_column(config.get("date_column") or {})


def period_grain(chart_type: str, config: dict | None) -> str:
    """The grain a card's periods are grouped by, empty for a span or none."""
    if chart_type != "Number":
        return ""
    return _period(_config_for_derivation(config, chart_type)).get("grain") or ""


def adjacent_bucket(granularity: str, start, direction: int = 1) -> datetime.datetime:
    """The start of the bucket after the one `start` opens, or before it with
    `direction` -1. A fiscal bucket follows the fiscal start day, which a month
    shorter than it moves."""
    start = get_datetime(start)
    months = {"fiscal_year": 12, "fiscal_quarter": 3}.get(granularity)
    if months:
        return get_datetime(get_fiscal_period(start, months, direction)[0])
    unit, count = {"quarter": ("months", 3)}.get(granularity) or (f"{granularity}s", 1)
    return add_to_date(start, **{unit: count * direction})


def _comparison_shifts(config: dict, span: str) -> list[dict]:
    """The spans the comparisons ask for, beside the configured one.

    A comparison states the question and the span answers it, so the shift is
    derived here rather than stored: the period before this one is the same span
    moved back by its own length, and a year back is the same span anchored a
    year earlier. A card whose period changed therefore fetches what its
    comparison now means, with nothing stored to go stale.

    Two values comparing against the same span ask for one span, so the same
    shift twice is one filter and one row.
    """
    shifts = []
    for source in comparison_sources("Number", config):
        shift = _comparison_shift({"source": source}, span)
        if shift and shift not in shifts:
            shifts.append(shift)

    return shifts


def _comparison_shift(comparison: dict, span: str) -> dict | None:
    """The span one comparison asks for, or nothing when it asks for no
    second span."""
    unit = _span_unit(span)
    if comparison.get("source") == "last year":
        # a fiscal start day clamps in a shorter month, so a calendar year back
        # can land in the period beside the one a year back
        if unit == "fiscal quarter":
            return {"unit": unit, "count": -4}
        return {"unit": "fiscal year" if unit == "fiscal year" else "year", "count": -1}
    if comparison.get("source") != "previous":
        return None

    return {"unit": unit, "count": -_span_periods(span)} if unit else None


def _timespan(window: dict, shift: dict | None) -> dict:
    """One span, as the engine reads it: the span, what it is anchored to, and
    how far the anchor moves."""
    timespan = {"span": window["span"]}
    if window.get("anchor"):
        timespan["anchor"] = window["anchor"]
    if shift:
        timespan["shift"] = shift

    return timespan


def _within(date_column: dict, timespan: dict) -> dict:
    return {
        "column": {"type": "column", "column_name": date_column["column_name"]},
        "operator": "within",
        "value": timespan,
    }


def _number_measures(config: dict) -> list[dict]:
    """The measures a Number Chart summarizes: its readings and their targets.

    A target read off a measure is a column of the card's own result, so the
    summarize has to include it even though no card is plotted behind it. Two
    readings measured against the same measure share one column, which is why
    the list is deduped by name. `_measure_name_errors` is what
    guarantees a shared name means a shared measure.
    """
    measures = []
    named = set()
    for measure in _all_number_measures(config):
        if measure["measure_name"] not in named:
            named.add(measure["measure_name"])
            measures.append(measure)

    return measures


def _all_number_measures(config: dict):
    """Every measure the card's config names, duplicates included: the readings
    first, then each reading's target. A comparison reads a period, which is a
    row of the readings and no measure of its own."""
    yield from _named_measures(config.get("number_columns"))
    for options in config.get("number_column_options") or []:
        measure = ((options or {}).get("target") or {}).get("measure") or {}
        if measure.get("measure_name"):
            yield measure


def _measure_name_errors(config: dict) -> list[str]:
    """The names that name two different measures on one card, empty when none do.

    A name is a column of the card's one result, and the card reads every
    reading and target back by name. Two measures under one name
    collapse to one column, so every card that named the other one silently
    reads a number it never asked for.
    """
    computations = {}
    errors = []
    for measure in _all_number_measures(config):
        name = measure["measure_name"]
        computation = _computation(measure)
        if name in computations and computations[name] != computation:
            errors.append(_('"{0}" names two different measures. Rename one.').format(name))
        computations.setdefault(name, computation)

    return errors


def _computation(measure: dict) -> str:
    """What a measure computes, minus how it is displayed.

    A target picked to match a reading names the same fold without keeping
    the reading's display options, and the two are still one column.
    """
    keys = ("expression", "column_name", "aggregation")
    return json.dumps({key: measure.get(key) for key in keys}, sort_keys=True, default=str)


def _add_donut_operation(operations: list[dict], config: dict):
    value_column = config.get("value_column") or {}
    operations.append(_summarize(measures=[value_column], dimensions=[config.get("label_column") or {}]))
    _add_order_by(operations, value_column.get("measure_name"), "desc")


def _add_funnel_operation(operations: list[dict], config: dict):
    # measures mode: every measure is a stage, aggregated over the whole result
    # with no grouping, so one row holds them all
    measures = _named_measures(config.get("measures"))
    if measures:
        operations.append(_summarize(measures=measures, dimensions=[]))
        return

    # grouped mode: one row per stage, biggest first
    value_column = config.get("value_column") or {}
    label_column = config.get("label_column") or {}
    if not value_column.get("measure_name") or not label_column.get("column_name"):
        return

    operations.append(_summarize(measures=[value_column], dimensions=[label_column]))
    _add_order_by(operations, value_column.get("measure_name"), "desc")


def _add_table_operation(operations: list[dict], config: dict):
    rows = _named_dimensions(config.get("rows"))
    columns = _named_dimensions(config.get("columns"))
    values = _named_measures(config.get("values"))

    if columns:
        operations.append(
            _pivot_wider(
                rows=rows,
                columns=columns,
                values=values,
                max_column_values=config.get("max_column_values") or DEFAULT_MAX_COLUMN_VALUES,
            )
        )
        return

    operations.append(_summarize(measures=values, dimensions=rows))


def _add_map_operation(operations: list[dict], config: dict):
    operations.append(
        _summarize(
            measures=[config.get("value_column") or {}],
            dimensions=[config.get("location_column") or {}],
        )
    )


def _add_sankey_operation(operations: list[dict], config: dict):
    # a link is one row per source and target, so the two of them group it
    operations.append(
        _summarize(
            measures=[config.get("value_column") or {}],
            dimensions=[config.get("source_column") or {}, config.get("target_column") or {}],
        )
    )


def _add_heatmap_operation(operations: list[dict], config: dict):
    # a cell is one row per pair of the two dimensions, so the two of them group it
    x_column = config.get("x_column") or {}
    y_column = config.get("y_column") or {}
    operations.append(
        _summarize(
            measures=[config.get("value_column") or {}],
            dimensions=[x_column, y_column],
        )
    )
    # A grid reads its axes off the row order: the renderer registers a category
    # the first time a row names it, so the order rows arrive in is the order the
    # axes are plotted in. Unsorted rows plot the months of a date column scattered.
    # Sorting on both cuts is what puts each axis in its own order.
    _add_order_by(operations, result_column(x_column), "asc")
    _add_order_by(operations, result_column(y_column), "asc")


def _add_bubble_operation(operations: list[dict], config: dict):
    measures = _named_measures([config.get("xAxis"), config.get("yAxis"), config.get("size_column")])
    dimensions = _named_dimensions([config.get("dimension"), config.get("quadrant_column")])
    operations.append(_summarize(measures=measures, dimensions=dimensions))


def _source(query: str) -> dict:
    # `workbook` is kept in the reference but never read to resolve it: a
    # query name is unique on the site. The shipped format writes 0 here.
    return {"type": "source", "table": {"type": "query", "workbook": "", "query_name": query}}


def _summarize(measures: list[dict], dimensions: list[dict]) -> dict:
    return {"type": "summarize", "measures": measures, "dimensions": dimensions}


def _pivot_wider(rows, columns, values, max_column_values) -> dict:
    return {
        "type": "pivot_wider",
        "rows": rows,
        "columns": columns,
        "values": values,
        "max_column_values": max_column_values,
    }


def _order_by(column_name: str, direction: str) -> dict:
    return {
        "type": "order_by",
        "column": {"type": "column", "column_name": column_name},
        "direction": direction,
    }


def count_of_rows() -> dict:
    """The measure a chart plots when it declares none of its own."""
    return {
        "column_name": "count",
        "data_type": "Integer",
        "aggregation": "count",
        "measure_name": "count_of_rows",
    }


def config_filter_group(config: dict | None) -> dict | None:
    """The filter operation a chart's config puts on its source query, or nothing.

    Derivation appends this, and so does every surface that answers a question
    about what one of the chart's columns holds: a reader asking a card's filter
    for its values is asking about the card, which reaches no further than what
    the chart published.
    """
    filters = (config or {}).get("filters") or {}
    if not filters.get("filters"):
        return None
    return {"type": "filter_group", **filters}


def _add_filters(operations: list[dict], config: dict):
    filter_group = config_filter_group(config)
    if filter_group:
        operations.append(filter_group)


def _add_axis_time_order(operations: list[dict], chart_type: str, config: dict):
    """An axis chart on a date x axis runs forwards, unless it already says so.

    A line joins its points in the order the rows arrive, and a summarize hands
    back no order at all, so a timeline nobody sorted plots itself doubling back
    on itself. Bars hide it: a time axis places each bar at its own date. So the
    sort is added here rather than at the renderer, where only one of the two
    marks would show it missing.

    Only for a dimension that has an order of its own. A chart grouped by
    status or territory keeps the order its author sorted it into — ranking is
    the reading there, and inventing one would be the implicit sort this avoids.

    Before the author's own sorts, because ibis reads the newest sort as the
    primary key. An author who sorted the chart said how they want to read it
    (a top-N by the measure is a ranking, not a timeline), so their sort is the
    primary one and this survives as the tiebreak. A chart nobody sorted runs
    forwards, which is the whole of what this is for.

    A sort the author put on the x column replaces this one rather than joining
    it, and stands where they wrote it: `_add_order_by` keeps one sort per
    column, the newest.
    """
    if chart_type not in AXIS_CHARTS:
        return

    dimension = (config.get("x_axis") or {}).get("dimension") or {}
    if dimension.get("data_type") not in ORDERED_TYPES:
        return

    column_name = result_column(dimension)
    if not column_name:
        return

    _add_order_by(operations, column_name, "asc")


def _add_order_by_from_config(operations: list[dict], config: dict):
    for sort in config.get("order_by") or []:
        column_name = (sort.get("column") or {}).get("column_name")
        if column_name and sort.get("direction"):
            _add_order_by(operations, column_name, sort["direction"])


def _add_order_by(operations: list[dict], column_name: str, direction: str):
    """One sort per column, last one wins.

    Two order-by operations on one column conflict, so a column already sorted
    keeps one. It is the newest one: the old operation is dropped and the sort
    is appended where the caller asked for it. Donut, Funnel, Heatmap and a
    date axis all sort before the config's own sorts are read, and writing an
    author's sort back into the slot one of those took would pin it ahead of
    every other sort they wrote. ibis reads the newest sort as the primary key,
    so the rest of their list would outrank it.
    """
    if not column_name:
        return

    operations[:] = [
        operation
        for operation in operations
        if not (operation["type"] == "order_by" and operation["column"]["column_name"] == column_name)
    ]
    operations.append(_order_by(column_name, direction))


def _config_for_derivation(config: dict | None, chart_type: str) -> dict:
    """The config as derivation reads it, whatever version wrote it.

    The rules of `normalize_chart_config` that a reader needs. Two configs
    still need them: one stored before the patch ran, and one a writer
    delivered without `validate`. The rules that decide what is rendered are left to it:
    an id minted here would be a new id on every read.
    """
    config = copy.deepcopy(config) if config else {}
    if chart_type == "Number":
        normalize_number_shapes(config)
    _axes_in_todays_shape(config)
    _name_dimensions(config)
    return config


def normalize_number_shapes(config: dict) -> bool:
    """The card's period, and every reading's target and comparison, written
    where the card reads them, in place. Answers whether anything moved.

    Three releases have written what a reading is measured against, and two have
    written the period it reads. Every reader reads the newest of each.
    `normalize_chart_config` therefore holds this rule and stores the card in
    that shape. `normalize_number_card_comparisons` runs it once over the cards
    already stored.
    """
    flag = config.pop("comparison", None)
    # the other chart-level flag: which way is up, once, for every reading
    better = config.pop("negative_is_better", None)
    moved = _raise_period(config) or flag is not None or better is not None

    columns = config.get("number_columns")
    if not isinstance(columns, list):
        # a config this cannot read is one `_slot_errors` reports on, so it has to
        # reach that far rather than raising on the way
        columns = []
    options = config.get("number_column_options")
    if not isinstance(options, list):
        options = []

    for index in range(len(columns)):
        while len(options) <= index:
            options.append({})
            moved = True
        if not isinstance(options[index], dict):
            # an option nothing can read is no option, and the reading beside it
            # is shown without one either way
            options[index] = {}
            moved = True
        beside = options[index]

        # a reading that said which way is up already overrode the chart, so the
        # chart's flag only fills the ones that said nothing
        if better and beside.get("negative_is_better") is None:
            beside["negative_is_better"] = better
            moved = True

        measured = _measured_against(beside, flag)
        if beside.pop("references", None) is not None:
            moved = True
        for key in ("target", "comparison"):
            if measured.get(key) and not beside.get(key):
                beside[key] = measured[key]
                moved = True

        moved = _normalize_comparison(beside) or moved
        moved = _comparison_to_target(beside) or moved

    if len(options) > len(columns):
        # an option outlives the reading it sits beside, and derivation reads the
        # options: a removed reading would keep adding a measure and a span
        del options[len(columns) :]
        moved = True

    if columns:
        config["number_column_options"] = options

    return moved


def _raise_period(config: dict) -> bool:
    """The period the card reads, moved off the date column and onto the chart.

    A `granularity` on the date column used to group the card, and `window` does
    that now. Both at once would group twice, so the `granularity` goes wherever
    a period is named, lifted into one when the chart names none.
    """
    date_column = config.get("date_column")
    if not isinstance(date_column, dict) or not date_column.get("granularity"):
        return False

    window = config.get("window")
    if window and not isinstance(window, dict):
        # a period shape no repair understands is left as it is, so
        # `config_errors` names it instead of this quietly writing over it
        return False
    window = window or {}
    if not window.get("span") and not window.get("grain"):
        config["window"] = {**window, "grain": date_column["granularity"]}

    # deleted, not set to `None`: a config is stored as JSON, so a key with no
    # value is a key the next load will not have
    del date_column["granularity"]
    return True


def _normalize_comparison(options: dict) -> bool:
    """A period comparison, written as the question it asks.

    A `window` comparison kept the shift that fetched it, which the period
    the card read at the time decided. The period decides that where the card is
    read now, so the shift is dropped and only the question is kept: the same
    span a year back is `last year`, and every other shift is the period before
    this one.
    """
    comparison = options.get("comparison")
    if not isinstance(comparison, dict) or comparison.get("source") != "window":
        return False

    shift = comparison.pop("shift", None) or {}
    year_back = shift.get("unit") in ("year", "fiscal year") and shift.get("count") == -1
    comparison["source"] = "last year" if year_back else "previous"
    return True


def _comparison_to_target(options: dict) -> bool:
    """A comparison with a fixed number or a Measure, moved to where it belongs.

    A comparison reads a period, and a fixed number or a Measure is a target.
    Without a target of its own, the reading takes the number as its target and
    prints the gap the comparison printed, under the caption it had. A reading
    that already aims at the same number was using the comparison to print its
    gap to the target, so the target takes over that gap and caption. A reading
    that aims at a different target keeps it, and its comparison is dropped: a
    card that wants a target and a second fixed number is two cards. A
    comparison naming no number printed nothing, so it goes too.
    """
    comparison = options.get("comparison")
    if not isinstance(comparison, dict) or comparison.get("source") not in ("constant", "measure"):
        return False

    del options["comparison"]
    against = named_number(comparison)
    if not against:
        return True

    target = options.get("target")
    if named_number(target) and not _same_number(named_number(target), against):
        return True

    target = dict(target) if named_number(target) else dict(against)
    target["gap"] = "delta" if comparison.get("show") == "delta" else "change"
    if comparison.get("label"):
        target["label"] = comparison["label"]
    options["target"] = target
    return True


def _same_number(one: dict, other: dict) -> bool:
    """Whether two named numbers are the same value, or Measures that compute
    the same fold."""
    if "value" in one or "value" in other:
        return one.get("value") == other.get("value")
    return _computation(one["measure"]) == _computation(other["measure"])


def named_number(against) -> dict:
    """The fixed number or the Measure a target or a comparison names, as a
    target holds it, or nothing when it names neither. A Measure with no name
    is one whose column the author has not picked yet."""
    if not isinstance(against, dict):
        return {}
    value = against.get("value")
    if isinstance(value, int | float) and not isinstance(value, bool):
        return {"value": value}
    measure = against.get("measure")
    if isinstance(measure, dict) and measure.get("measure_name"):
        return {"measure": measure}
    return {}


def _measured_against(options: dict, flag) -> dict:
    """What the reading is measured against, read the way the card reads it:
    what the reading names, else the `references` it named, else the chart's
    flag."""
    if options.get("target") or options.get("comparison"):
        return {}

    references = options.get("references")
    if isinstance(references, list):
        return _from_references(references)

    return {"comparison": {"source": "previous"}} if flag else {}


def _from_references(references: list) -> dict:
    """A movement in the list is the comparison, an attainment the target."""

    def moves(reference: dict) -> bool:
        return reference.get("show") in ("change", "delta") or reference.get("source") == "previous"

    references = [r for r in references if isinstance(r, dict)]
    leading = next((i for i, r in enumerate(references) if moves(r)), -1)
    aim = next(
        (i for i, r in enumerate(references) if i != leading and r.get("show") == "attainment"),
        -1,
    )

    measured = {}
    if leading != -1:
        reference = references[leading]
        comparison = {"source": reference.get("source")}
        if reference.get("value") is not None:
            comparison["value"] = reference["value"]
        if reference.get("measure"):
            comparison["measure"] = reference["measure"]
        comparison["show"] = "delta" if reference.get("show") == "delta" else "change"
        if reference.get("label"):
            comparison["label"] = reference["label"]
        measured["comparison"] = comparison
    if aim != -1:
        reference = references[aim]
        measured["target"] = (
            {"measure": reference["measure"]}
            if reference.get("measure")
            else {"value": reference.get("value")}
        )

    return measured


def _axis_with_dimension(axis) -> dict:
    """An axis used to be the dimension itself, before it grew display options."""
    if isinstance(axis, dict) and axis.get("column_name"):
        return {"dimension": axis}
    return axis


def _y_axis_as_object(y_axis) -> dict:
    """The value axis used to be the list of measures plotted on it."""
    return {"series": [{"measure": measure} for measure in y_axis]}


# The single-Dimension slots a config can hold, over every chart type. The
# counterpart of `DIMENSION_SLOTS` in the frontend's chart helpers.
DIMENSION_SLOTS = (
    "date_column",
    "label_column",
    "source_column",
    "target_column",
    "x_column",
    "y_column",
    "dimension",
    "quadrant_column",
    "location_column",
)
MEASURE_SLOTS = ("value_column", "size_column", "xAxis", "yAxis")
MEASURE_LIST_SLOTS = ("number_columns", "measures", "values")

# What a picker left in a slot beside the Dimension or the Measure it wrote
# there: the `label` and the `value` the dropdown showed the column with, and on
# the older ones the `type` and the `resolvedSlots` that resolved it. Named one
# by one, because a slot keeps every key it holds that is not one of these —
# a field a chart type gains later is the author's, not a dropdown's leftover.
DROPDOWN_KEYS = ("label", "value", "type", "resolvedSlots")

# The maps a config keys by text its author wrote: a Measure's name in
# `number_formats`, a region a source returned under `region_mappings`, a
# column's name in `text_wrap`. A key there names nothing a chart type declares,
# so the number rules read the values and never the keys — a Measure named `max`
# is not a number box. `column_widths` is one too, and has its own branch below
# because its values are the numbers.
USER_KEYED_MAPS = frozenset({"number_formats", "text_wrap", "world", "india"})

# Every key a chart type declares as a number. A number box wrote its text, and
# a cleared box wrote `''`, which is not absent to the reader that falls back on
# a default.
NUMBER_KEYS = frozenset(
    {
        "limit",
        "min",
        "max",
        "max_slices",
        "max_split_values",
        "max_column_values",
        "decimal",
        "decimals",
        "xAxis_refLine",
        "yAxis_refLine",
    }
)


def normalize_chart_config(config: dict, chart_type: str | None = None) -> dict:
    """The config in the shape every reader reads. The one given is not touched.

    The rewrite of every older config shape, as one pass over one config. The
    builder used to do this on load, which put the rewrite and the author's own
    edit in the same save. `validate` does it on the way in, and
    `insights.patches.normalize_chart_configs` does it once over the stored
    rows.

    The order is the old load path's. An axis un-flattens before anything names
    the dimensions in it. A reference line reads the series a hidden one has
    already left.

    Idempotent: a config already in the shape comes back equal to itself.
    """
    written = copy.deepcopy(config)

    if chart_type == "Number":
        normalize_number_shapes(written)

    _axes_in_todays_shape(written)
    _name_dimensions(written)
    _identify_readings(written)
    _hidden_series_to_tooltip(written)
    _axis_bounds_as_numbers(written)
    _identify_reference_lines(written)
    _series_marks_in_lower_case(written)
    _numbers_where_a_number_is_declared(written)
    _slots_hold_what_they_declare(written)
    return written


def _axes_in_todays_shape(config: dict) -> None:
    """The axes an older release wrote differently, in the shape they hold now."""
    if config.get("x_axis"):
        config["x_axis"] = _axis_with_dimension(config["x_axis"])
    if config.get("split_by"):
        config["split_by"] = _axis_with_dimension(config["split_by"])
    if isinstance(config.get("y_axis"), list):
        config["y_axis"] = _y_axis_as_object(config["y_axis"])


def _name_dimensions(config: dict) -> None:
    """A dimension is labelled by its column until its author relabels it."""
    for dimension in _config_dimensions(config):
        if not dimension.get("dimension_name") and dimension.get("column_name"):
            dimension["dimension_name"] = dimension["column_name"]


def number_readings(config: dict | None) -> list[str]:
    """The ids of the readings a Number chart states, in its order, as a cell
    names them and `numberReadings` in `charts/adapter/number.ts` reads them.
    One saved without an id goes by its Measure's name, the id
    `_identify_readings` gives it. Two under one id are one reading."""
    columns = (config or {}).get("number_columns")
    if not isinstance(columns, list):
        return []
    ids = (c.get("id") or c["measure_name"] for c in columns if isinstance(c, dict) and c.get("measure_name"))
    return list(dict.fromkeys(ids))


def _identify_readings(config: dict) -> None:
    """A Number card's reading, and the id a dashboard cell names it by.

    The reading takes its Measure's name, which is the name a cell written
    before ids named it by — `reading_id` in `resize_dashboard_cells.py` reads
    it the same way. The builder used to mint this on load, so opening a card
    saved before ids existed wrote one into it.
    """
    readings = config.get("number_columns")
    if not isinstance(readings, list):
        return
    for reading in readings:
        if isinstance(reading, dict) and not reading.get("id"):
            reading["id"] = reading.get("measure_name") or secrets.token_hex(4)


def _hidden_series_to_tooltip(config: dict) -> None:
    """`hide_from_chart` plotted a series at zero opacity and kept it out of the
    legend, which left its value reaching the tooltip and nothing else.
    `tooltip.measures` says that directly.

    A chart that hid every series is left alone: moving them all leaves nothing
    to plot, and the adapter renders nothing at all rather than an empty plot.
    """
    series = (config.get("y_axis") or {}).get("series") if isinstance(config.get("y_axis"), dict) else None
    if not isinstance(series, list):
        return

    hidden = [s for s in series if isinstance(s, dict) and s.get("hide_from_chart")]
    if not hidden or len(hidden) == len(series):
        return

    in_tooltip = (config.get("tooltip") or {}).get("measures") or []
    named = {m.get("measure_name") for m in in_tooltip if isinstance(m, dict)}
    moved = [
        s["measure"]
        for s in hidden
        if isinstance(s.get("measure"), dict)
        and s["measure"].get("measure_name")
        and s["measure"]["measure_name"] not in named
    ]

    config["tooltip"] = {"measures": [*in_tooltip, *moved]}
    config["y_axis"]["series"] = [s for s in series if not (isinstance(s, dict) and s.get("hide_from_chart"))]


def _axis_bounds_as_numbers(config: dict) -> None:
    """The form wrote a bound as text, and a cleared box wrote `''`. The
    renderer reads `''` as a bound and pins the axis at zero."""
    y_axis = config.get("y_axis")
    if not isinstance(y_axis, dict):
        return
    for bound in ("min", "max"):
        if bound not in y_axis:
            continue
        number = _as_number(y_axis[bound])
        if number is None:
            del y_axis[bound]
        else:
            y_axis[bound] = number


def _identify_reference_lines(config: dict) -> None:
    """A line's id, and `statistic` read as the `aggregate` it became.

    The form keys its rows on the id: keyed by index, removing one line re-keys
    every line after it. `statistic` read every plotted number on the axis, so
    it named no Measure — the nearest one is the first series that axis plots.
    """
    y_axis = config.get("y_axis")
    lines = y_axis.get("reference_lines") if isinstance(y_axis, dict) else None
    if not isinstance(lines, list):
        return

    series = y_axis.get("series") or []
    for line in lines:
        if not isinstance(line, dict):
            continue
        if not line.get("id"):
            line["id"] = secrets.token_hex(4)
        if not line.get("statistic"):
            line.pop("statistic", None)
            continue
        if not line.get("aggregate"):
            align = "Right" if line.get("align") == "Right" else "Left"
            plotted = [s for s in series if isinstance(s, dict)]
            target = next((s for s in plotted if (s.get("align") or "Left") == align), None)
            target = target or (plotted[0] if plotted else None)
            measure_name = ((target or {}).get("measure") or {}).get("measure_name")
            if measure_name:
                line["aggregate"] = line["statistic"]
                line["measure_name"] = measure_name
                line["axis"] = "y"
        line.pop("statistic", None)


def _series_marks_in_lower_case(config: dict) -> None:
    """The Y Axis form wrote 'Line' and 'Bar' where a series type declares
    'line' and 'bar'. The renderer refuses a mark it does not know and plots the
    chart's own instead. A series saved in the old case therefore stopped
    plotting as itself."""
    y_axis = config.get("y_axis")
    series = y_axis.get("series") if isinstance(y_axis, dict) else None
    if not isinstance(series, list):
        return
    for serie in series:
        if isinstance(serie, dict) and isinstance(serie.get("type"), str):
            serie["type"] = serie["type"].lower()


def _numbers_where_a_number_is_declared(node) -> None:
    """Every number key of every slot, holding the number it names.

    One walk, not one repair per field. The control wrote the bad value, not
    the slot, so every slot that control reached holds it.
    """
    if isinstance(node, list):
        for item in node:
            _numbers_where_a_number_is_declared(item)
        return
    if not isinstance(node, dict):
        return

    for key, value in list(node.items()):
        if key == "column_widths" and isinstance(value, dict):
            node[key] = {column: _as_number(width) for column, width in value.items()}
            node[key] = {column: width for column, width in node[key].items() if width is not None}
        elif key in USER_KEYED_MAPS and isinstance(value, dict):
            for held in value.values():
                _numbers_where_a_number_is_declared(held)
        elif key in NUMBER_KEYS and not isinstance(value, bool):
            number = _as_number(value)
            if number is None:
                del node[key]
            else:
                node[key] = number
        else:
            _numbers_where_a_number_is_declared(value)


def _slots_hold_what_they_declare(config: dict) -> None:
    """Drops what a picker left beside a Dimension or a Measure, so each slot
    holds only what it declares."""
    for slot in (*_config_dimensions(config), *_config_measures(config)):
        for key in DROPDOWN_KEYS:
            slot.pop(key, None)


def _config_dimensions(config: dict) -> list[dict]:
    """Every Dimension a config holds, in whichever slot holds it."""
    dimensions = []

    def collect(dimension):
        if isinstance(dimension, dict):
            dimensions.append(dimension)

    for axis in ("x_axis", "split_by"):
        if isinstance(config.get(axis), dict):
            collect(config[axis].get("dimension"))
    for slot in DIMENSION_SLOTS:
        collect(config.get(slot))
    for slot in ("rows", "columns"):
        if isinstance(config.get(slot), list):
            for item in config[slot]:
                collect(item)

    return dimensions


def _config_measures(config: dict) -> list[dict]:
    """Every Measure a config holds, in whichever slot holds it."""
    measures = []

    def collect(measure):
        if isinstance(measure, dict):
            measures.append(measure)

    if isinstance(config.get("y_axis"), dict):
        for serie in config["y_axis"].get("series") or []:
            if isinstance(serie, dict):
                collect(serie.get("measure"))
    if isinstance(config.get("tooltip"), dict):
        for measure in config["tooltip"].get("measures") or []:
            collect(measure)
    for slot in MEASURE_SLOTS:
        collect(config.get(slot))
    for slot in MEASURE_LIST_SLOTS:
        if isinstance(config.get(slot), list):
            for item in config[slot]:
                collect(item)

    return measures


def _as_number(value):
    """A number box's value as the number it names, or nothing at all. The
    counterpart of `asNumber` in the frontend's typed input helpers."""
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None  # nosemgrep - a value that does not convert names no number
    if not math.isfinite(number):
        return None
    return int(number) if number.is_integer() else number


# every slot derivation reads, and the kind of thing it must hold to be read: a
# dict names one thing (a column, a measure, a filter group) and a list names
# several, each item naming one. Nested slots are read the same way, one level in.
SLOT_SHAPES = {
    "x_axis": {"dimension": {}},
    "split_by": {"dimension": {}},
    "y_axis": {"series": [{"measure": {}}]},
    "date_column": {},
    "label_column": {},
    "value_column": {},
    "location_column": {},
    "source_column": {},
    "target_column": {},
    "x_column": {},
    "y_column": {},
    "xAxis": {},
    "yAxis": {},
    "size_column": {},
    "dimension": {},
    "quadrant_column": {},
    "filters": {"filters": [{}]},
    "number_columns": [{}],
    "number_column_options": [{"target": {"measure": {}}, "comparison": {"measure": {}}}],
    "window": {},
    "measures": [{}],
    "rows": [{}],
    "columns": [{}],
    "values": [{}],
    "order_by": [{"column": {}}],
}


def _malformed_slots(config: dict | None, chart_type: str | None = None) -> list[str]:
    """The slots holding something derivation cannot read.

    A slot that holds a bare string where a column belongs names nothing, and no
    repair can make it name something: the chart is misconfigured, the same as
    one with the slot left empty. Reporting it is what lets the checks in
    `config_errors`, and derivation after them, ask a slot what it names.
    """
    if not config:
        return []
    if not isinstance(config, dict):
        return [_("Chart config must be an object")]

    return _slot_errors(_config_for_derivation(config, chart_type), SLOT_SHAPES, "")


# The word a slot is named by on screen. `config_errors` states these for a slot
# the chart type reads and the config leaves empty. A slot holding the wrong kind
# is the same slot, so a reader is told about it in the same words. Untranslated
# here: the message is built per request, where the reader's language is known.
SLOT_WORDS = {
    "x_axis": "X-axis",
    "split_by": "Split by",
    "y_axis": "Y-axis",
    "date_column": "Date column",
    "label_column": "Label column",
    "value_column": "Value column",
    "location_column": "Location column",
    "source_column": "Source column",
    "target_column": "Target column",
    "x_column": "X-axis",
    "y_column": "Y-axis",
    "xAxis": "X-axis",
    "yAxis": "Y-axis",
    "size_column": "Size",
    "dimension": "Dimension",
    "quadrant_column": "Quadrant",
    "filters": "Filters",
    "number_columns": "Number column",
    "number_column_options": "Reading options",
    "window": "Period",
    "measures": "Measures",
    "rows": "Rows",
    "columns": "Columns",
    "values": "Values",
    "order_by": "Sort",
}


def _malformed_slot_error(slot: str) -> str:
    """Which slot of the chart cannot be read, in the word the form calls it.

    An author reads this where the chart would be, and so does a reader on a
    dashboard. The dotted path underneath is a stored JSON key, which is neither
    of their vocabulary. This module reads no document and writes none, so it
    is not the layer that logs one either.
    """
    word = SLOT_WORDS.get(slot.split(".")[0])
    return _("{0} is malformed").format(_(word) if word else slot)


def _slot_errors(value, shape, slot: str) -> list[str]:
    if not value:
        return []

    if isinstance(shape, list):
        if not isinstance(value, list):
            return [_malformed_slot_error(slot)]
        return [error for item in value for error in _slot_errors(item, shape[0], slot)]

    if not isinstance(value, dict):
        return [_malformed_slot_error(slot)]

    return [
        error
        for key, inner in shape.items()
        for error in _slot_errors(value.get(key), inner, f"{slot}.{key}" if slot else key)
    ]


def result_column(dimension: dict) -> str:
    """The name a dimension's column comes back under, which is what a sort names.

    A dimension renames its output column, and falls back to the column it reads.
    """
    return (dimension or {}).get("dimension_name") or (dimension or {}).get("column_name") or ""


def _named_measures(measures) -> list[dict]:
    return [m for m in (measures or []) if m and m.get("measure_name")]


def _named_dimensions(dimensions) -> list[dict]:
    return [d for d in (dimensions or []) if d and d.get("column_name")]
