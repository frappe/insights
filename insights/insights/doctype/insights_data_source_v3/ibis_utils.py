import ast
import html
import re
import sys
import time
import traceback
import zlib
from contextlib import contextmanager
from datetime import date, datetime
from functools import cached_property
from typing import TYPE_CHECKING

import frappe
import ibis
import numpy as np
import pandas as pd
import sqlglot as sg
import sqlparse
from frappe.utils.data import flt
from frappe.utils.safe_exec import SERVER_SCRIPT_FILE_PREFIX, safe_eval, safe_exec
from ibis.backends.sql import SQLBackend
from ibis.common.annotations import SignatureValidationError
from ibis.common.exceptions import IbisTypeError
from ibis.expr.datatypes import DataType, Decimal
from ibis.expr.operations.relations import DatabaseTable, Field, InMemoryTable, Project
from ibis.expr.types import Expr
from ibis.expr.types import Table as IbisQuery

import insights
from insights import not_permitted, user_permissions
from insights.cache_utils import make_digest
from insights.cancellation import (
    cancel_requested,
    cancellable_live_query,
    current_request_id,
    raise_cancelled,
    was_cancelled,
)
from insights.compat import ServiceUnavailableError
from insights.exceptions import (
    ExpressionSyntaxError,
    QueryCancelled,
    QueryRefused,
    QueryTimeout,
    UnknownColumn,
)
from insights.insights.doctype.insights_data_source_v3.connectors.duckdb import (
    QueryTimeLimitExceeded,
    time_limit,
)
from insights.insights.doctype.insights_data_source_v3.data_warehouse import (
    get_data_store_time_limit,
    is_warehouse,
    take_data_store_slot,
    yield_data_store_slot,
)
from insights.insights.doctype.insights_table_v3.insights_table_v3 import (
    InsightsTablev3,
    held_back_key,
    strip_schema_prefix,
)
from insights.insights.query_builders.sql_functions import (
    day_bounds,
    handle_timespan,
    is_calendar,
    minute_bounds,
    resolve_timespan,
    typed_instant,
    within_days,
    within_minutes,
)
from insights.insights.query_utils import (
    alias_qualified_tables,
    check_source_workbook,
    count_sql_statements,
    extract_sql_table_refs,
    fold_identifiers,
    get_direct_dependencies,
    real_table_refs,
    runs_stored_procedure,
    strip_sql_comments,
    table_reference,
    unbound_reads,
)
from insights.permission_user import get_permission_user, script_session
from insights.resources import single_flight
from insights.utils import create_execution_log, log_failed_execution
from insights.utils import deep_convert_dict_to_dict as _dict

from .ibis.functions import _apply_granularity, _one_per_row
from .ibis.utils import (
    assert_expression_has_no_io,
    called_names,
    expression_context,
    get_functions,
    item_reads,
    names_read,
    table_names,
)
from .sandbox import NotDefined, expression_globals, script_globals

if TYPE_CHECKING:
    from .insights_data_source_v3 import InsightsDataSourcev3

try:
    from frappe.concurrency_limiter import concurrent_limit
except ImportError:
    # Fallback no-op decorator if concurrency_limiter is not available (e.g. in older versions of Frappe)
    def concurrent_limit(limit=None, wait_timeout=None):
        def decorator(func):
            return func

        return decorator


# the relation a `sql_column` fragment selects from, standing for the pipeline so far
SQL_COLUMN_RELATION = "_insights_sql_column"

# the alias a native SQL query is nested under before ibis sees it
NATIVE_SQL_RELATION = "_insights_native_sql"

# how long a native query's checked text and its bound text are kept for the
# next build of the same SQL, as long as a query's results are kept by default
NATIVE_SQL_CACHE_EXPIRY = 3600

# The aggregations whose group values add up to the value of the whole. Only
# these let a set of groups be read as parts of one total: two groups' averages
# do not average, and two distinct counts do not add. An expression measure
# names no aggregation at all, so it is never one of them.
ADDITIVE_AGGREGATIONS = ("sum", "count")


# the summarize carries a money measure's currency code as `<measure>__currency`,
# because the code must survive aggregation. The client reads it by that name
# (`currencyColumnName` in query/helpers.ts), so the suffix is a contract. A column
# so named is hidden in every schema read.
CARRIED_CURRENCY_SUFFIX = "__currency"


def is_carried_currency_column(name: str) -> bool:
    return name.endswith(CARRIED_CURRENCY_SUFFIX)


# a carried currency is the only kind of hidden column today
def is_hidden_column(name: str) -> bool:
    return is_carried_currency_column(name)


def linked_currency_codes(doctype: str, fieldname: str) -> dict[str, str]:
    """Each document's currency code, by name.

    Read without a permission check, as desk prints any Currency field whose
    options name a link: a reader of a company's amounts need not read Company.
    Only a field that links to Currency is read, so a code is all this reveals.
    """
    if not frappe.db.exists("DocType", doctype):
        return {}
    field = frappe.get_meta(doctype).get_field(fieldname)
    if not field or field.fieldtype != "Link" or field.options != "Currency":
        return {}
    return dict(
        frappe.get_all(doctype, fields=["name", fieldname], filters={fieldname: ["is", "set"]}, as_list=True)
    )


def get_carried_currency_columns(measures) -> dict[str, str]:
    """Carried column name to the source column it is read from."""
    return {
        f"{measure['measure_name']}{CARRIED_CURRENCY_SUFFIX}": measure["currency_column"]
        for measure in measures or []
        if measure.get("format") == "currency" and measure.get("currency_column")
    }


def null_check(is_null, x):
    if is_null:
        rt = x.isnull()
        if x.type().is_string():
            rt = rt | (x == "")
    else:
        rt = x.notnull()
        if x.type().is_string():
            rt = rt & (x != "")
    return rt


FILTER_OPERATORS = {
    ">": lambda x, y: x > y,
    "<": lambda x, y: x < y,
    "=": lambda x, y: x == y,
    "!=": lambda x, y: x != y,
    ">=": lambda x, y: x >= y,
    "<=": lambda x, y: x <= y,
    "in": lambda x, y: x.isin(y),
    "not_in": lambda x, y: ~x.isin(y),
    "is_set": lambda x, y: null_check(False, x),
    "is_not_set": lambda x, y: null_check(True, x),
    "contains": lambda x, y: x.like(f"%{y}%"),
    "not_contains": lambda x, y: ~x.like(f"%{y}%"),
    "starts_with": lambda x, y: x.like(f"{y}%"),
    "ends_with": lambda x, y: x.like(f"%{y}"),
    "between": lambda x, y: x.between(y[0], y[1]),
    "within": lambda x, y: handle_timespan(x, y),
}

# A bare date on a date or timestamp column names a whole day, so each operator reads
# it as the day's bounds rather than its midnight: `<=` takes the whole day,
# `>` starts the next one.
DAY_OPERATORS = {
    "=": lambda x, start, end: (x >= start) & (x < end),
    "!=": lambda x, start, end: (x < start) | (x >= end),
    ">": lambda x, start, end: x >= end,
    ">=": lambda x, start, end: x >= start,
    "<": lambda x, start, end: x < start,
    "<=": lambda x, start, end: x < end,
}

AGGREGATIONS = {
    "count": lambda column: column.count(),
    "count_distinct": lambda column: column.nunique(),
    "sum": lambda column: column.sum(),
    "avg": lambda column: column.mean(),
    "min": lambda column: column.min(),
    "max": lambda column: column.max(),
}

# The label a `pivot_wider` gives the values it did not keep. The engine makes
# it up at run time, so it matches no value of the column under it, and a drill
# cannot filter the surface by it. See `chart_drill._rule_filters`.
PIVOT_OTHERS = "Others"

# where a build records the splits that replaced a tail of values with `Others`
PIVOT_TAILS = "insights_pivot_tails"

# `full` is the client's word for what ibis calls an outer join
JOIN_TYPES = {"inner": "inner", "left": "left", "right": "right", "full": "outer"}

# sqlglot underlines the token it stopped at with terminal codes
TERMINAL_CODES = re.compile(r"\x1b\[[0-9;]*m")


def sqlglot_message(error: Exception) -> str:
    return TERMINAL_CODES.sub("", str(error))


# frappe's exceptions, and so every one Insights derives from them. Each carries
# a message for the reader. Any other error is a Python or ibis one
FRAPPE_ERRORS = tuple(
    value
    for value in vars(frappe.exceptions).values()
    if isinstance(value, type) and issubclass(value, Exception) and value.__module__ == "frappe.exceptions"
)


class CircularQueryReferenceError(frappe.ValidationError):
    """Raised when a circular query reference is detected during query building."""

    pass


BARE_MINUTE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")


def parse_bare_minute(value):
    """The minute a `YYYY-MM-DD HH:MM` value names, or None for anything else.

    A Datetime filter writes a time to the minute, and like a bare date it names
    the whole of it, so `<= 16:30` keeps the row stamped 16:30:30.
    """
    if not isinstance(value, str) or not BARE_MINUTE.match(value):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None  # nosemgrep - a value that does not parse names no minute


def parse_bare_date(value):
    """The date a `YYYY-MM-DD` value names, or None for anything else."""
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None  # nosemgrep - a value that does not parse names no date


def typed_value(column, value):
    """A date or time a filter names, typed as the column it is compared with. See `typed_instant`."""
    if isinstance(value, list):
        return [typed_value(column, item) for item in value]
    if not isinstance(value, str) or not is_calendar(column):
        return value
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        return value
    return value if instant.tzinfo else typed_instant(column, instant)


def get_union_type(left: DataType, right: DataType) -> DataType | str:
    """The type a union casts both sides of a column to. It keeps the digits and the
    time of day of either side; types with nothing in common take the left's."""
    if left.is_numeric() and right.is_numeric():
        if left.is_integer() and right.is_integer():
            return "int64"
        if left.is_floating() or right.is_floating():
            return "float64"
        scales = [0 if dtype.is_integer() else dtype.scale for dtype in (left, right)]
        # PostgreSQL's plain numeric has no scale and keeps every digit. DuckDB stops at
        # 38 digits, and 19 of them hold any int64 before the point
        return Decimal() if None in scales else Decimal(38, min(max(scales), 19))
    if left.is_date() and right.is_timestamp():
        return right
    return left


def pivot_name(column):
    """The pivot column a split value lands in.

    NULL gets a name of its own: `NULL IN (...)` is never true and a pivot
    names no NULL column, so without one its rows fall out of every series.
    """
    return column.cast("string").fill_null("null")


class IbisQueryBuilder:
    def __init__(self, doc, active_operation_idx=None):
        self.doc = doc
        self.title = self.doc.title or self.doc.name
        self.active_operation_idx = active_operation_idx
        self.use_live_connection = bool(doc.use_live_connection)
        self.force = False
        self.import_if_not_exists = True
        self.operations = doc.operations
        # held-back keys for the columns this query's removes and renames took
        # off `self.query`. The author does not see them either; see `_whole_tables`
        self.dropped_by_writer: set[str] = set()
        self.set_operations()

    def set_operations(self):
        operations = frappe.parse_json(self.operations)
        adhoc_filters_by_query = getattr(frappe.local, "insights_adhoc_filters", None) or {}

        if (
            self.active_operation_idx is not None
            and self.active_operation_idx >= 0
            and self.active_operation_idx < len(operations)
        ):
            operations = operations[: self.active_operation_idx + 1]

        if self.doc.name in adhoc_filters_by_query:
            adhoc_filters = adhoc_filters_by_query[self.doc.name]
            if (
                adhoc_filters
                and isinstance(adhoc_filters, dict)
                and adhoc_filters.get("type") == "filter_group"
                and adhoc_filters.get("filters")
            ):
                # Filter out expression-based filters, keep only rule-based filters
                adhoc_filters["filters"] = [
                    f for f in adhoc_filters["filters"] if not f.get("expression", {}).get("type")
                ]
                if adhoc_filters["filters"]:
                    operations.append(adhoc_filters)

        self.operations = operations

    def build(self) -> IbisQuery:
        if not hasattr(frappe.local, "_insights_building_queries"):
            frappe.local._insights_building_queries = set()

        # in the outermost build, clear what earlier builds recorded. What they
        # held back for permlevel or were narrowed by does not apply to this one
        if not frappe.local._insights_building_queries:
            not_permitted.forget_held_back()
            user_permissions.forget()
            forget_folded_tails()

        if self.doc.name in frappe.local._insights_building_queries:
            raise CircularQueryReferenceError(
                frappe._('Circular query reference detected while building "{0}"').format(self.title)
            )

        frappe.local._insights_building_queries.add(self.doc.name)
        try:
            self.check_trusted_code()
            self.query = None
            for idx, operation in enumerate(self.operations):
                operation = _dict(operation)
                try:
                    self.query = self.perform_operation(operation)
                except (
                    CircularQueryReferenceError,
                    not_permitted.NotPermitted,
                    ServiceUnavailableError,
                    QueryTimeout,
                    QueryCancelled,
                ):
                    # Not Permitted is a normal answer, not a broken operation. The
                    # card names what it needs. Neither is a busy data store, which
                    # the client retries, nor a query stopped at the time limit or
                    # by its reader
                    raise
                except Exception as e:
                    self.throw_in_operation(e, idx, operation)
            return self.query
        finally:
            frappe.local._insights_building_queries.discard(self.doc.name)

    def throw_in_operation(self, error: Exception, idx: int, operation) -> None:
        """Throw `error` again, led by the operation it failed in, and for a
        nested query by its title. The UI and frappectl show the message log, so
        the new message replaces the error's own.

        The cause is the error's class, then its own text and, for an
        expression, its source. Only whoever may edit the query reads the text,
        as `throw_connection_error` tells the driver's text only to whoever may
        configure the source. Every other reader, a Guest on a public dashboard
        included, gets the class alone."""
        named = f" '{operation.new_name}'" if operation.get("new_name") else ""
        where = f"Operation {idx + 1} ({operation.type}{named})"
        if len(frappe.local._insights_building_queries) > 1:
            where += f" in query '{self.title}'"

        log = frappe.local.message_log
        if log and log[-1].get("__frappe_exc_id") == getattr(error, "__frappe_exc_id", False):
            frappe.clear_last_message()
        if nested := getattr(error, "operation_message", None):
            # a query this one reads named its operation already, and `str()` of a
            # `SyntaxError` or a `KeyError` does not read the message it was thrown with
            cause = nested
        elif not frappe.has_permission("Insights Query v3", "write", self.doc):
            cause = type(error).__name__
        elif isinstance(error, QueryRefused):
            # a sentence the engine wrote for the author, which its class adds nothing to
            cause = html.escape(str(error), quote=False)
        elif isinstance(error, FRAPPE_ERRORS):
            # a bare `raise frappe.PermissionError` leaves its message in the flags
            text = str(error) or frappe.flags.error_message
            cause = f"{type(error).__name__}: {text}" if text else type(error).__name__
        else:
            cause = html.escape(f"{type(error).__name__}: {error}", quote=False)
        error.operation_message = f"{html.escape(where, quote=False)}: {cause}"
        frappe.throw(error.operation_message, error)

    def check_trusted_code(self):
        from insights.permissions import check_trusted_code_author

        # the Builder runs unsaved content, so compare it with the saved chart it
        # runs as. Otherwise compare it with its query: for a throwaway preview,
        # the source query, because no document stores the preview
        stored = frappe.db.get_value("Insights Chart v3", self.doc.name, "config")
        if stored is None:
            stored = frappe.db.get_value("Insights Query v3", self.doc.execution_reference, "operations")
        check_trusted_code_author([(self.title, self.operations, stored)])

    def perform_operation(self, operation):
        if operation.type == "source":
            return self.apply_source(operation)
        elif operation.type == "join":
            return self.apply_join(operation)
        elif operation.type == "union":
            return self.apply_union(operation)
        elif operation.type == "filter":
            return self.apply_filter(operation)
        elif operation.type == "filter_group":
            return self.apply_filter_group(operation)
        elif operation.type == "select":
            return self.apply_select(operation)
        elif operation.type == "rename":
            return self.apply_rename(operation)
        elif operation.type == "remove":
            return self.apply_remove(operation)
        elif operation.type == "mutate":
            return self.apply_mutate(operation)
        elif operation.type == "sql_column":
            return self.apply_sql_column(operation)
        elif operation.type == "cast":
            return self.apply_cast(operation)
        elif operation.type == "summarize":
            return self.apply_summary(operation)
        elif operation.type == "order_by":
            return self.apply_order_by(operation)
        elif operation.type == "limit":
            return self.apply_limit(operation)
        elif operation.type == "pivot_wider":
            return self.apply_pivot(operation, "wider")
        elif operation.type == "custom_operation":
            return self.apply_custom_operation(operation)
        elif operation.type == "sql":
            return self.apply_sql(operation)
        elif operation.type == "code":
            return self.apply_code(operation)

        # Not `return self.query`: skipping an operation nobody recognises answers
        # with a table that is missing a column, a filter or a join, and nothing
        # says so. A query written by a newer client has to fail, not quietly
        # return different numbers.
        frappe.throw(
            frappe._("This query uses an operation this version does not know: {0}").format(operation.type),
            QueryRefused,
        )

    @cached_property
    def saved_references(self):
        """The references this execution is already authorized for.

        Read from the row, not from the document being built: that one may have
        come from a request body, which authorizes nothing.

        Two rows are read. A saved query stores the dependencies `validate`
        authorized. A chart's execution reads its stored `query` link, which
        `check_chart_query_access` authorized when it was saved. That chart is
        the one `runs_as` entered, never one named in the request.
        """
        from insights.permission_user import declaring_document

        references = set(get_direct_dependencies(self.doc.get("name")))

        declaring = declaring_document()
        if declaring and declaring.doctype == "Insights Chart v3":
            if chart_query := frappe.db.get_value(declaring.doctype, declaring.name, "query"):
                references.add(chart_query)

        return references

    @cached_property
    def stored_workbook(self):
        """The workbook of the saved query being built, read from its row.

        None for a document with no row: a chart's own pipeline, or the
        Builder's unsaved one. `check_query_reference` checks their references.
        """
        name = self.doc.get("name")
        return frappe.db.get_value("Insights Query v3", name, "workbook") if name else None

    def check_query_reference(self, query_name):
        """A saved reference is authorised. Anything else is checked now."""
        if query_name in self.saved_references:
            return

        from insights.permissions import check_referenced_query_access

        check_referenced_query_access(query_name)

    def get_table_or_query(self, table_args) -> tuple[IbisQuery, set[str]]:
        """The relation `table_args` names, and what its author removed from it."""
        _table = None
        dropped_by_writer = set()

        if table_args.type == "table":
            _table = InsightsTablev3.get_ibis_table(
                table_args.data_source,
                table_args.table_name,
                use_live_connection=self.use_live_connection,
                import_if_not_exists=self.import_if_not_exists,
            )
        if table_args.type == "query":
            self.check_query_reference(table_args.query_name)
            if self.stored_workbook:
                check_source_workbook(self.stored_workbook, table_args.query_name)
            q = frappe.get_doc("Insights Query v3", table_args.query_name)
            builder = q.get_builder(
                use_live_connection=self.use_live_connection,
                force=self.force,
                import_if_not_exists=self.import_if_not_exists,
            )
            _table, dropped_by_writer = builder.query, builder.dropped_by_writer

        if _table is None:
            frappe.throw(frappe._("Table or Query not found"), UnknownColumn)

        return _table, dropped_by_writer

    def get_column(self, column_name, throw=True, table=None, dropped_by_writer=frozenset()):
        """The column `column_name` names, on the query being built or on `table`,
        whose author removed `dropped_by_writer`.

        This is the one place that turns "this column is not here" into an
        answer, so every operation that names a column calls it, a join's own
        selection included. A column this build held back makes the chart Not
        Permitted, not a broken operation the author must fix.
        """
        query = table
        if table is None:
            query, dropped_by_writer = self.query, self.dropped_by_writer

        # 1. Exact match
        if column_name in query.columns:
            return query[column_name]

        # 2. Sanitized name match (handles capitalisation / special-char differences)
        if sanitize_name(column_name) in query.columns:
            return query[sanitize_name(column_name)]

        # A name this build held back is refused, not missing, and that stops
        # every caller. The two fallbacks below handle columns stored under an
        # older naming. A held-back column is not one of those: the one column
        # ending in `_<name>` would be the other side of a join, used silently.
        # `throw` decides how to stop, not whether: a caller that continues
        # without the column gets None.
        if doctype := self.held_back(column_name, query, dropped_by_writer):
            if throw:
                not_permitted.refuse([doctype])
            return None

        # 3. Suffix match: handles the case where a stored column name was produced
        #    in live-connection mode (e.g. "tabhd_ticket_priority_name") but the
        #    query now runs against the warehouse, where rename_duplicate_columns
        #    prepends the data-source schema prefix and produces a longer name
        #    (e.g. "support_frappe_io_tabhd_ticket_priority_name").
        #    We only match when exactly one column ends with "_{column_name}" so
        #    that ambiguous / short suffixes are never silently resolved to the
        #    wrong column.
        suffix = f"_{column_name}"
        suffix_matches = [col for col in query.columns if col.endswith(suffix)]
        if len(suffix_matches) == 1:
            return query[suffix_matches[0]]

        # 4. Schema-prefix-strip match: handles the case where a stored column name
        #    was produced in old warehouse mode (e.g. "frappe_cloud_tabinvoice_item_parent")
        #    but the query now runs without the data-source schema prefix, producing
        #    the shorter name "tabinvoice_item_parent" (new warehouse behaviour after
        #    PR #953 + revert of get_ibis_table_name).
        #    We scan all DatabaseTable nodes in the current ibis expression tree to
        #    collect the schema names that are actually present in this query, then
        #    try stripping each as a leading prefix before checking for a column match.
        all_dt = query.op().find_topmost(DatabaseTable)
        schemas = {
            dt.namespace.database
            for dt in all_dt
            if dt.namespace and dt.namespace.database and dt.namespace.database != "main"
        }
        for schema in schemas:
            prefix = f"{schema}_"
            if column_name.startswith(prefix):
                remainder = column_name[len(prefix) :]
                if remainder in query.columns:
                    return query[remainder]
                if sanitize_name(remainder) in query.columns:
                    return query[sanitize_name(remainder)]

        if throw:
            frappe.throw(f"Column {column_name} does not exist in the table", UnknownColumn)

    def held_back(self, column_name: str, relation: IbisQuery, dropped_by_writer: set[str]) -> str | None:
        """The doctype `column_name` was held back from for permlevel, under `relation`.

        Checked on the relation the name was looked up on, because that decides
        what the name means. A column held back from another table of the same
        build says nothing about this one. Neither does a column this relation
        removed itself, before the reader's permissions applied.
        """
        held = not_permitted.held_back_columns()
        for table in _whole_tables(relation, held, dropped_by_writer):
            doctype = not_permitted.held_back_doctype(held_back_key(table, column_name))
            if doctype:
                return doctype

        return None

    def apply_source(self, source_args):
        source, self.dropped_by_writer = self.get_table_or_query(source_args.table)
        return source

    def apply_join(self, join_args):
        right_table, right_dropped = self.get_right_table(join_args)
        join_condition = self.translate_join_condition(join_args, right_table, right_dropped)
        join_type = JOIN_TYPES.get(join_args.join_type)
        if join_type is None:
            frappe.throw(frappe._("Join type {0} is not supported").format(join_args.join_type), QueryRefused)
        # each side keeps its own removals: a remove on the right took nothing
        # off the left, even when both read the same table
        right_table = self.rename_duplicate_columns(right_table, right_dropped)
        return self.query.join(
            right_table,
            join_condition,
            how=join_type,
        )

    def get_right_table(self, join_args):
        right_table, dropped_by_writer = self.get_table_or_query(join_args.table)

        if not join_args.select_columns:
            return right_table, dropped_by_writer

        named = [col.column_name for col in join_args.select_columns]

        if join_args.join_condition and join_args.join_condition.right_column:
            named.append(join_args.join_condition.right_column.column_name)

        # through `get_column`, so a held-back column makes the chart Not Permitted
        select_columns = {}
        for name in named:
            if not name:
                continue
            column = self.get_column(name, table=right_table, dropped_by_writer=dropped_by_writer)
            select_columns[column.get_name()] = column

        if join_args.join_condition and join_args.join_condition.join_expression:
            expression = self.evaluate_expression(
                join_args.join_condition.join_expression.expression,
                right=(right_table, dropped_by_writer),
            )
            columns_from_exp = self.get_columns_from_expression(expression)
            # an expression names columns of both tables; keep only this table's
            for name in columns_from_exp or []:
                if name in right_table.columns:
                    select_columns[name] = right_table[name]

        return right_table.select(list(select_columns.values())), dropped_by_writer

    def get_columns_from_expression(
        self,
        expression: Expr,
        table: str | None = None,
    ):
        exp_columns = expression.op().find_topmost(Field)
        if not table:
            return list({col.name for col in exp_columns})

        columns = set()
        for col in exp_columns:
            col_table = col.rel.find_topmost(DatabaseTable)[0]
            if col_table and col_table.name == table:
                columns.add(col.name)

        return list(columns)

    def translate_join_condition(self, join_args, right_table, right_dropped):
        def left_eq_right_condition(left_column, right_column):
            if left_column and right_column and left_column.column_name and right_column.column_name:
                rt = right_table
                lc = self.get_column(left_column.column_name)
                rc = rt[right_column.column_name]
                return lc.cast(rc.type()) == rc

            frappe.throw(frappe._("Join condition is not valid"), QueryRefused)

        join_condition = join_args.join_condition
        if join_condition.join_expression and join_condition.join_expression.expression:
            return self.evaluate_expression(
                join_condition.join_expression.expression,
                right=(right_table, right_dropped),
            )
        else:
            return left_eq_right_condition(
                join_condition.left_column,
                join_condition.right_column,
            )

    def rename_duplicate_columns(self, right_table, right_dropped: set[str]):
        """Prefix the right table's columns that collide with the left's, as
        they would for the author: held-back columns on either side count."""
        query: IbisQuery = self.query
        held = not_permitted.held_back_columns()
        left = _side(query, held, self.dropped_by_writer)
        right = _side(right_table, held, right_dropped)
        right_table_name = get_ibis_table_name(right_table)
        right_table_name = sanitize_name(right_table_name)

        duplicate_columns = {col for col in right_table.columns if left(col)}
        if not duplicate_columns:
            return right_table

        def is_conflicting(col):
            return left(col) or right(col)

        def get_new_name(col):
            new_name = f"{right_table_name}_{col}"
            if not is_conflicting(new_name):
                return new_name

            n = 1
            while is_conflicting(f"{new_name}_{n}"):
                n += 1
                if n > 20:
                    frappe.throw(frappe._("Too many duplicate columns"), QueryRefused)

            return f"{new_name}_{n}"

        return right_table.rename(**{get_new_name(col): col for col in duplicate_columns})

    def apply_union(self, union_args):
        other_table, other_dropped = self.get_table_or_query(union_args.table)
        # a union keeps only the columns both sides have, so a remove on either
        # side takes the column off for the author
        self.dropped_by_writer = self.dropped_by_writer | other_dropped

        current_columns = set(self.query.columns)
        other_columns = set(other_table.columns)
        common_columns = current_columns.intersection(other_columns)

        if not common_columns:
            frappe.throw(
                frappe._("Both tables must have at least one common column to perform union"),
                title=frappe._("Cannot Perform Union"),
            )

        # ensure columns have the same data types
        for col in common_columns:
            left_col_type = self.query.schema()[col]
            right_col_type = other_table.schema()[col]
            if left_col_type != right_col_type:
                col_type = get_union_type(left_col_type, right_col_type)
                self.query = self.query.cast({col: col_type})
                other_table = other_table.cast({col: col_type})

        self.query = self.query.select(common_columns)
        other_table = other_table.select(common_columns)
        return self.query.union(other_table, distinct=union_args.distinct)

    def apply_filter(self, filter_args):
        condition = self.make_filter_condition(filter_args)
        return self.query.filter(condition)

    def make_filter_condition(self, filter_args):
        if hasattr(filter_args, "expression") and filter_args.expression:
            return self.evaluate_expression(filter_args.expression.expression)

        filter_column = filter_args.column
        filter_operator = filter_args.operator
        filter_value = filter_args.value

        left = self.get_column(filter_column.column_name)
        operator_fn = self.get_operator(filter_operator)

        if operator_fn is None:
            frappe.throw(f"Operator {filter_operator} is not supported", QueryRefused)

        right_column = (
            self.get_column(filter_value.column_name)
            if getattr(filter_value, "column_name", None) is not None
            else None
        )

        if filter_operator in ["contains", "not_contains"]:
            filter_value = filter_value.replace("%", "")

            if left.type().is_numeric():
                left = left.cast("string")

        if filter_operator == "between":
            start = filter_value[0]
            end = filter_value[1]

            first, last = parse_bare_date(start), parse_bare_date(end)
            if first and last:
                return within_days(left, first, last)
            first, last = parse_bare_minute(start), parse_bare_minute(end)
            if first and last and is_calendar(left):
                return within_minutes(left, first, last)

            if isinstance(start, str) and isinstance(end, str):
                contains_time = ":" in start or ":" in end
                if not contains_time:
                    start = f"{start} 00:00:00"
                    end = f"{end} 23:59:59"

            filter_value = [start, end]

        day = parse_bare_date(filter_value) if right_column is None else None
        if day and filter_operator in DAY_OPERATORS and is_calendar(left):
            return DAY_OPERATORS[filter_operator](*day_bounds(left, day, day))
        minute = parse_bare_minute(filter_value) if right_column is None else None
        if minute and filter_operator in DAY_OPERATORS and is_calendar(left):
            return DAY_OPERATORS[filter_operator](*minute_bounds(left, minute, minute))

        right_value = right_column if right_column is not None else typed_value(left, filter_value)
        return operator_fn(left, right_value)

    def get_operator(self, operator):
        return FILTER_OPERATORS.get(operator)

    def apply_filter_group(self, filter_group_args):
        filters = filter_group_args.filters
        if not filters:
            return self.query

        logical_operator = filter_group_args.logical_operator
        conditions = [self.make_filter_condition(filter) for filter in filters]

        if logical_operator == "And":
            return self.query.filter(ibis.and_(*conditions))
        elif logical_operator == "Or":
            return self.query.filter(ibis.or_(*conditions))

        frappe.throw(f"Logical operator {logical_operator} is not supported", QueryRefused)

    def apply_select(self, select_args):
        select_args = _dict(select_args)
        resolved_names = [self.get_column(col).get_name() for col in select_args.column_names]
        return self.query.select(resolved_names)

    def apply_rename(self, rename_args):
        old_name = self.get_column(rename_args.column.column_name).get_name()
        new_name = sanitize_name(rename_args.new_name)
        self.drop_by_writer([old_name])
        return self.query.rename(**{new_name: old_name})

    def apply_remove(self, remove_args):
        present = []
        held = []
        for column_name in remove_args.column_names:
            column = self.get_column(column_name, throw=False)
            if column is not None:
                present.append(column.get_name())
            elif self.held_back(column_name, self.query, self.dropped_by_writer):
                # the author removes it too. Record it, because its table is still
                # under the relation
                held.append(column_name)

        self.drop_by_writer(present + held)
        return self.query.drop(*present) if present else self.query

    def drop_by_writer(self, names: list[str]) -> None:
        """Record the names a remove or rename takes off `self.query`, for every table under it."""
        tables = [
            frappe.scrub(strip_schema_prefix(dt.name)) for dt in self.query.op().find_topmost(DatabaseTable)
        ]
        self.dropped_by_writer = self.dropped_by_writer | {
            held_back_key(table, name) for table in tables for name in names
        }

    def apply_cast(self, cast_args):
        col_name = self.get_column(cast_args.column.column_name).get_name()
        dtype = self.get_ibis_dtype(cast_args.data_type)
        return self.query.cast({col_name: dtype})

    def get_ibis_dtype(self, data_type):
        return {
            "String": "string",
            "Integer": "int64",
            "Decimal": "float64",
            "Date": "date",
            "Datetime": "timestamp",
            "Time": "time",
            "Text": "string",
            "JSON": "json",
            "Array": "array<json>",
            "Auto": "",
        }[data_type]

    def apply_mutate(self, mutate_args):
        new_name = sanitize_name(mutate_args.new_name)
        new_column = self.evaluate_expression(mutate_args.expression.expression)
        dtype = self.get_ibis_dtype(mutate_args.data_type)
        if dtype:
            new_column = new_column.cast(dtype)
        return self.query.mutate(**{new_name: new_column})

    def apply_sql_column(self, sql_column_args):
        """Add one column from a raw SQL expression.

        Written by the v2 migrator, for the constructs v2 expressed in SQL and v3
        has no expression for. ibis has no scalar-level SQL escape - only
        `Table.sql()` - so this is a relation-level operation and not a `mutate`.

        `new_name` is not sanitized, unlike `apply_mutate` and `apply_rename`: a
        migrated column keeps the name the v2 charts and filters already use.
        """
        new_name = sql_column_args.new_name
        raw_sql = sql_column_args.raw_sql

        if not new_name or not raw_sql or not raw_sql.strip():
            frappe.throw(
                frappe._("A SQL column needs both a name and an expression"),
                QueryRefused,
            )

        if not sql_column_args.data_source:
            frappe.throw(
                frappe._("A SQL column needs the data source its expression is written for"),
                QueryRefused,
            )

        data_source = frappe.get_doc("Insights Data Source v3", sql_column_args.data_source)
        source_dialect = data_source.get_sqlglot_dialect()

        raw_sql = sqlparse.format(sql=raw_sql, strip_comments=True).strip()

        alias = sg.to_identifier(new_name, quoted=True).sql(dialect=source_dialect)
        statement = f"SELECT *, {raw_sql} AS {alias} FROM {SQL_COLUMN_RELATION}"
        select = self._validate_sql_column_statement(statement, source_dialect)
        # the SQL reads only the columns left to the reader, so a held-back name
        # is missing here, as it is from `get_column`
        self.refuse_held_back_in_sql(select, {SQL_COLUMN_RELATION: self.query}, self.dropped_by_writer)

        if not self.use_live_connection:
            statement = self._transpile_sql_to_duckdb(statement, source_dialect)

        # the alias is what puts the current pipeline in scope: without it ibis emits
        # `FROM <original table>` and any column derived mid-pipeline is unresolvable
        query = self.query.alias(SQL_COLUMN_RELATION).sql(statement)

        dtype = self.get_ibis_dtype(sql_column_args.data_type) if sql_column_args.data_type else None
        return query.cast({new_name: dtype}) if dtype else query

    def _validate_sql_column_statement(self, statement: str, dialect: str) -> sg.exp.Select:
        """Validate the assembled statement, not the expression alone.

        An expression parsed on its own is read as the start of a statement, so
        `replace(...)` reads as MySQL's REPLACE. In place, it is one projection.
        """
        try:
            parsed = sg.parse(statement, dialect=dialect)
        except Exception as e:
            frappe.throw(
                frappe._("Failed to parse the SQL column expression: {0}").format(sqlglot_message(e)),
                QueryRefused,
            )

        if len(parsed) != 1 or not isinstance(parsed[0], sg.exp.Select):
            frappe.throw(
                frappe._("A SQL column expression must be a single expression"),
                QueryRefused,
            )

        select = parsed[0]
        tables = {table.name for table in select.find_all(sg.exp.Table)}
        nested = len(list(select.find_all(sg.exp.Select))) > 1 or select.find(sg.exp.Subquery)
        if nested or tables != {SQL_COLUMN_RELATION}:
            frappe.throw(
                frappe._("A SQL column expression cannot read another table"),
                QueryRefused,
            )
        if reads := unbound_reads(select):
            frappe.throw(
                frappe._("A SQL column expression cannot read data through {0}").format(
                    frappe.utils.escape_html(", ".join(reads))
                ),
                QueryRefused,
            )
        return select

    def apply_summary(self, summarize_args):
        if any(dimension.get("windows") for dimension in summarize_args.dimensions):
            return self.aggregate_by_window(summarize_args)

        aggregates = [self.translate_measure(measure) for measure in summarize_args.measures]
        aggregates = {agg.get_name(): agg for agg in aggregates}
        aggregates.update(self.translate_carried_currencies(summarize_args.measures))
        group_bys = [self.translate_dimension(dimension) for dimension in summarize_args.dimensions]
        return self.query.aggregate(**aggregates, by=group_bys)

    def translate_carried_currencies(self, measures):
        carried = {}
        for name, source in get_carried_currency_columns(measures).items():
            # a missing column must not fail the query; it carries null and the amount prints bare
            col = self.get_currency_codes(source)
            if col is None:
                carried[name] = ibis.null().cast("string")
                continue
            # min and max skip nulls, so a row with no code is checked apart
            one_currency = (col.min() == col.max()) & ~col.isnull().any()
            carried[name] = ibis.ifelse(one_currency, col.min(), ibis.null()).cast("string")
        return carried

    def get_currency_codes(self, source: str):
        """The currency code of each row. `source` is a column of codes, or a
        Currency field's options in frappe's form, `Company:company:default_currency`:
        the `default_currency` of the Company the row's `company` names.
        """
        if source.count(":") != 2:
            return self.get_column(source, throw=False)

        doctype, link_column, fieldname = source.split(":")
        link = self.get_column(link_column, throw=False)
        codes = linked_currency_codes(doctype, fieldname)
        if link is None or not codes:
            return None
        return link.cast("string").substitute(codes, else_=ibis.null().cast("string"))

    def aggregate_by_window(self, summarize_args):
        """One aggregate per span, unioned, each named by the date it starts on.

        A card grouped by spans gets one row per span whatever it covers, and
        the start dates sort the spans oldest first, the order a number card
        reads its rows in. A span holding no rows is a row too, with null
        measures: the card reads its rows by position, so a span that came back
        as nothing would hand the reading its neighbor's figure. A span has
        no dates until here, because the clock and the fiscal calendar are only
        known while the query runs.

        Every span reads its own stretch whole, so spans that overlap both count
        the rows they share: a span longer than the shift its comparison moves
        by (a year of months against last year) still reads the figure for the
        whole of it.

        The span is the whole of the grouping. A dimension beside it would cut
        each span again, and a second span dimension has no meaning: two sets
        of spans name no rows in common.
        """
        dimensions = summarize_args.dimensions
        if len(dimensions) != 1 or not dimensions[0].get("windows"):
            frappe.throw(frappe._("A summarize grouped by a span can group by nothing else"), QueryRefused)

        windowed = dimensions[0]

        column = self.get_column(windowed.column_name)
        window_name = windowed.dimension_name or windowed.column_name
        dtype = self.get_ibis_dtype(windowed.data_type) if windowed.data_type else None

        base = self.query
        rows = []
        for start, end in sorted({resolve_timespan(window) for window in windowed.windows}):
            self.query = base.filter(within_days(column, start, end))

            aggregates = [self.translate_measure(measure) for measure in summarize_args.measures]
            aggregates = {agg.get_name(): agg for agg in aggregates}
            aggregates.update(self.translate_carried_currencies(summarize_args.measures))

            label = ibis.literal(start)
            label = label.cast(dtype) if dtype else label
            # projected beside the aggregate, not grouped by: an ungrouped
            # aggregate over no rows is still one row, with null measures. The
            # card reads its rows by position, so a span that drops out shifts
            # every reading onto the wrong span.
            row = self.query.aggregate(**aggregates).mutate(**{window_name: label})
            rows.append(row.select(window_name, *aggregates))

        self.query = base
        return ibis.union(*rows)

    def apply_order_by(self, order_by_args):
        order_by_column = self.get_column(order_by_args.column.column_name, throw=False)
        if order_by_column is None:
            return self.query
        order_fn = ibis.asc if order_by_args.direction == "asc" else ibis.desc
        return self.query.order_by(order_fn(order_by_column))

    def apply_limit(self, limit_args):
        limit = clamp(limit_args.limit, 1, 10_00_000)
        return self.query.limit(limit)

    def apply_pivot(self, pivot_args, pivot_type):
        rows = [self.translate_dimension(dimension) for dimension in pivot_args["rows"]]
        columns = [self.translate_dimension(dimension) for dimension in pivot_args["columns"]]
        values = [self.translate_measure(measure) for measure in pivot_args["values"]]

        if pivot_type == "wider":
            source = self.query
            measures = {value.get_name(): value for value in values}
            self.query = source.group_by(*rows, *columns).aggregate(**measures)

            names_from = [col.get_name() for col in columns]
            max_names = pivot_args.get("max_column_values", 10)
            max_names = int(max_names)
            max_names = max(1, min(max_names, 100))
            value_names = [value.get_name() for value in values]
            # ranking sums the measure, which only says which series is biggest
            # when the measure adds up
            first = (pivot_args["values"] or [{}])[0]
            additive = (first.get("aggregation") or "") in ADDITIVE_AGGREGATIONS
            names, has_tail = self.get_top_pivot_names(names_from, value_names if additive else [], max_names)
            self.query = self.query.mutate(**{name: pivot_name(self.query[name]) for name in names_from})

            # If we've limited the number of distinct column values, bucket the
            # remaining values into an "Others" group so charts show the rest.
            # This currently supports the common case of a single pivot column.
            if has_tail and len(columns) == 1:
                selected_names = [str(v) for v in names.flatten()]

                # relabel the rows, not the groups: the average of the tail is not the
                # sum of its averages, so "Others" is measured over its own rows
                col_name = columns[0].get_name()
                split = pivot_name(columns[0])
                folded = ibis.cases((split.isin(selected_names), split), else_=PIVOT_OTHERS)
                self.query = source.group_by(*rows, folded.name(col_name)).aggregate(**measures)
                # recorded here, because only this run knows which values it kept:
                # that depends on the rows it saw
                _fold_tail_into_others(col_name)

                # ensure the pivot names include the 'Others' bucket
                names = [str(name) for name in selected_names]
                names.append(PIVOT_OTHERS)

            return self.query.pivot_wider(
                id_cols=[row.get_name() for row in rows],
                names_from=names_from,
                names_sep="___",
                names=names,
                values_from=[value.get_name() for value in values],
                values_agg="sum",
            )

        return self.query

    def get_top_pivot_names(self, names_from, value_names, max_names):
        """The distinct column values a pivot keeps, and whether it cut any.

        Everything the cut leaves out lands in "Others", so this ranking decides
        which series a chart plots. Rank by the measure, not by the value's own
        name: alphabetical order drops the largest series into the tail. Several
        measures rank by the first. With none, and with a measure that does not
        add up, whose sum ranks nothing, the pivot only shows which groups
        exist, so the number of rows ranks them.

        The names come back in their own ascending order, which becomes the
        column order. A split on a date stays chronological that way.
        """
        rank = self.query[value_names[0]].sum() if value_names else self.query.count()
        ranked = self.query.aggregate(**{"__rank__": rank}, by=names_from)
        # names_from breaks a tie, so an equal measure keeps the same set every run
        ranked = ranked.order_by([ibis.desc("__rank__"), *names_from])
        # one past the cap tells a real cut apart from a set that just fits, which
        # keeps an empty "Others" column out of the result
        ranked = ranked.limit(max_names + 1)

        # the name is computed by the database, so it is the very string the
        # split column becomes in `apply_pivot`
        labels = [f"__name_{i}__" for i in range(len(names_from))]
        ranked = ranked.mutate(
            **{label: pivot_name(ranked[name]) for label, name in zip(labels, names_from, strict=True)}
        )

        if is_warehouse(ranked.get_backend()):
            # a request that waited on another's run gave its slot back
            take_data_store_slot()
            with time_limit(
                ranked.get_backend(), get_data_store_time_limit(), cancel_requested(current_request_id())
            ):
                top = ranked.execute()
        else:
            top = ranked.execute()
        has_tail = len(top) > max_names
        # sorted by the value, not its name, so numbers and dates keep their order
        top = top.head(max_names).sort_values(names_from, na_position="last")
        return top[labels].values, has_tail

    def apply_custom_operation(self, operation):
        return self.evaluate_expression(operation.expression.expression)

    def apply_sql(self, sql_args):
        data_source = sql_args.data_source
        raw_sql = sql_args.raw_sql

        ds = frappe.get_doc("Insights Data Source v3", data_source)
        db = ds._get_ibis_backend() if self.use_live_connection else insights.warehouse.db
        source_dialect = ds.get_sqlglot_dialect()

        # the checks and the spelling of the tables depend only on the SQL and the
        # data source, so the next build of the same SQL reuses them. Not on
        # PostgreSQL, where the table a name reads depends on the tables listed
        checked_key = (
            None
            if ds.database_type == "PostgreSQL"
            else "insights:native_sql:checked:"
            + make_digest(
                insights.__version__,
                ds.name,
                ds.database_type,
                source_dialect,
                self.use_live_connection,
                raw_sql,
            )
        )
        checked = checked_key and frappe.cache.get_value(checked_key)
        if checked:
            calls_procedure, raw_sql, tables = checked
        else:
            calls_procedure = runs_stored_procedure(raw_sql)
            raw_sql = strip_sql_comments(raw_sql)
            raw_sql = self._validate_native_sql(
                raw_sql, use_live_connection=self.use_live_connection, data_source=ds, dialect=source_dialect
            )
            tables = self._get_sql_table_names(raw_sql, data_source=ds, dialect=source_dialect)
            if checked_key:
                frappe.cache.set_value(
                    checked_key, (calls_procedure, raw_sql, tables), expires_in_sec=NATIVE_SQL_CACHE_EXPIRY
                )

        # the data store reads DuckDB, so from the transpile on, that is the dialect
        # this query is written in
        target_dialect = source_dialect if self.use_live_connection else "duckdb"

        # raw SQL names its own tables, so each one is replaced with a binding
        # that applies the reader's permissions, unless the binding reads what
        # the table name already reads (`_binding_is_the_table`). This covers every SQL query
        # except a stored procedure call, which names no table and is trusted
        # code (`trusted_code_of`). `_validate_native_sql` refuses the other
        # shapes a binding cannot be built for, instead of running them unbound
        bindings = self._get_sql_table_bindings(
            db,
            data_source,
            tables,
            use_live_connection=self.use_live_connection,
        )
        binding_sql = {reference: ibis.to_sql(table_expr) for reference, table_expr in bindings.items()}

        supports_stored_procedure = ds.database_type in ["PostgreSQL", "MSSQL", "MariaDB"]
        runs_procedure = (
            supports_stored_procedure and ds.enable_stored_procedure_execution and calls_procedure
        )

        # The bindings are built for every reader on every build: they hold the
        # reader's permissions, down to the rows a share or a User Permission
        # allows. What follows them, the rewrite and the schema the database
        # reports for it, depends only on the SQL, the bindings' text and the
        # schemas of the tables they read. So the next build that binds the same
        # way, for this reader or any other, reuses it. A binding that changes
        # changes the key, so a permission is never read from the cache. Only a
        # build that passed `refuse_held_back_in_sql` and the schema probe is kept.
        # A binding that reads an in-memory table, such as the names a User
        # Permission allows on the Data Store, is named anew on each build, so
        # its key would never be found again.
        bound_key = None
        if (
            not runs_procedure
            and raw_sql.lower().startswith(("select", "with"))
            and not any(binding.op().find(InMemoryTable) for binding in bindings.values())
        ):
            bound_key = "insights:native_sql:bound:" + make_digest(
                insights.__version__,
                ds.name,
                target_dialect,
                self.use_live_connection,
                raw_sql,
                *(f"{ref}\n{binding_sql[ref]}\n{bindings[ref].schema()!r}" for ref in sorted(bindings)),
                # what `refuse_held_back_in_sql` reads besides the bindings, so a
                # hit is a build that refused nothing with the same inputs
                sorted(not_permitted.held_back_columns()),
            )
            if bound := frappe.cache.get_value(bound_key):
                sql, schema = bound
                return db.sql(zlib.decompress(sql).decode(), schema=schema)

        if raw_sql.lower().startswith(("select", "with")):
            parsed = sg.parse_one(raw_sql, dialect=source_dialect)
            self.refuse_held_back_in_sql(parsed, bindings)
        replace_map = {
            reference: binding_sql[reference]
            for reference, table_expr in bindings.items()
            if not self._binding_is_the_table(reference, tables[reference], table_expr)
        }

        if not self.use_live_connection:
            raw_sql = self._transpile_sql_to_duckdb(raw_sql, source_dialect)

        raw_sql = self._replace_sql_tables(raw_sql, replace_map, dialect=target_dialect)

        if runs_procedure:
            current_date = date.today().strftime("%Y-%m-%d")  # Format: 'YYYY-MM-DD'
            raw_sql = raw_sql.replace("@Today", f"'{current_date}'")

            result = db.raw_sql(raw_sql)

            columns = [desc[0] for desc in result.description]
            rows = result.fetchall()

            df = pd.DataFrame.from_records(rows, columns=columns)

            results = ibis.memtable(df)

        elif raw_sql.strip().lower().startswith(("select", "with")):
            sql = self._hide_ctes_from_ibis(raw_sql, dialect=target_dialect)
            results = db.sql(sql)
            if bound_key:
                frappe.cache.set_value(
                    bound_key,
                    (zlib.compress(sql.encode()), results.schema()),
                    expires_in_sec=NATIVE_SQL_CACHE_EXPIRY,
                )

        else:
            frappe.throw(
                frappe._("SQL query must start with a SELECT or WITH statement"),
                QueryRefused,
                title=frappe._("Invalid SQL Query"),
            )

        return results

    def _validate_native_sql(
        self,
        raw_sql: str,
        use_live_connection: bool,
        data_source: "InsightsDataSourcev3",
        dialect: sg.Dialect | None = None,
    ) -> str:
        """Refuse a SQL query that the rest of `apply_sql` cannot run correctly, and
        return it with its table names spelled as the database resolves them.

        All the refusals are here together, because a refusal raised from
        inside a rewrite looks like a bug in the rewrite.
        """
        raw_sql = raw_sql.strip()

        # one statement, on every path: ibis cannot run two — `db.sql` on a pair
        # fails while it reads the schema — and both rewrites below read the first
        # statement only, so a second one would be dropped rather than refused
        if count_sql_statements(raw_sql) > 1:
            frappe.throw(
                frappe._("Multiple SQL statements are not supported for native queries"),
                QueryRefused,
                title=frappe._("Unsupported SQL Query"),
            )

        if not use_live_connection:
            if runs_stored_procedure(raw_sql):
                frappe.throw(
                    frappe._("Stored procedures are not supported with Data Store for native queries"),
                    QueryRefused,
                    title=frappe._("Unsupported SQL Query"),
                )

        # a stored procedure names no table, and its text is not SQL sqlglot reads
        if not runs_stored_procedure(raw_sql):
            raw_sql = alias_qualified_tables(fold_identifiers(raw_sql, dialect), dialect)

        # every table a SQL query names is replaced with a permission-filtered
        # select of the table the data source lists. A schema it does not read
        # has no such table
        for ref in extract_sql_table_refs(raw_sql, dialect=dialect):
            # `sales.orders` names schema `sales` and a table literally named
            # "sales.orders" alike, in a binding and in the listed tables
            if data_source.database_type == "PostgreSQL" and "." in ref.name:
                frappe.throw(
                    frappe._("Table names with a dot are not supported for native queries: {0}").format(
                        ref.name
                    ),
                    QueryRefused,
                    title=frappe._("Unsupported SQL Query"),
                )
            if ref.catalog or not data_source.sql_table_name(ref.name, ref.db):
                frappe.throw(
                    frappe._("{0} is not in a schema this data source reads").format(ref.reference),
                    QueryRefused,
                    title=frappe._("Unsupported SQL Query"),
                )

        if runs_stored_procedure(raw_sql):
            return raw_sql

        try:
            parsed = sg.parse_one(raw_sql, dialect=dialect)
        except Exception as e:
            frappe.throw(
                frappe._("Failed to parse the SQL query: {0}").format(sqlglot_message(e)),
                QueryRefused,
                title=frappe._("Invalid SQL Query"),
            )

        if reads := unbound_reads(parsed):
            frappe.throw(
                frappe._("A native query can read only named tables, not {0}").format(
                    frappe.utils.escape_html(", ".join(reads))
                ),
                QueryRefused,
                title=frappe._("Unsupported SQL Query"),
            )

        return raw_sql

    def _transpile_sql_to_duckdb(self, raw_sql: str, source_dialect: str | None) -> str:
        if not source_dialect or source_dialect == "duckdb":
            return raw_sql

        try:
            transpiled_sql = sg.transpile(raw_sql, read=source_dialect, write="duckdb")
        except Exception as e:
            frappe.throw(
                frappe._("Failed to translate SQL query for Data Store execution: {0}").format(
                    sqlglot_message(e)
                ),
                QueryRefused,
                title=frappe._("Unsupported SQL Query"),
            )

        if not transpiled_sql:
            frappe.throw(
                frappe._("Failed to translate SQL query for Data Store execution"),
                QueryRefused,
                title=frappe._("Unsupported SQL Query"),
            )

        return transpiled_sql[0]

    def _get_sql_table_names(
        self, raw_sql: str, data_source: "InsightsDataSourcev3", dialect: sg.Dialect | None
    ) -> dict[str, str]:
        """Each table reference in `raw_sql`, mapped to the table it reads."""
        return {
            ref.reference: data_source.sql_table_name(ref.name, ref.db)
            for ref in extract_sql_table_refs(raw_sql, dialect=dialect)
        }

    def _get_sql_table_bindings(
        self,
        db,
        data_source: str,
        tables: dict[str, str],
        use_live_connection: bool,
    ) -> dict[str, IbisQuery]:
        """The permission-filtered relation that replaces each table the SQL names.

        Every table gets one, even with no `WHERE`, because a held-back column
        also narrows a table.

        A binding is passed to `db` as SQL text, so ibis never executes it and
        never registers the in-memory tables it names. On the Data Store these
        hold the rows desk allows, read from the live site. They are registered
        here, as ibis does before it executes an expression.
        """
        bindings = {}

        for reference, table_name in tables.items():
            table_expr = InsightsTablev3.get_ibis_table(
                data_source,
                table_name,
                use_live_connection=use_live_connection,
                import_if_not_exists=self.import_if_not_exists,
            )
            db._register_in_memory_tables(table_expr)
            bindings[reference] = table_expr

        return bindings

    def _binding_is_the_table(self, reference: str, table_name: str, binding: IbisQuery) -> bool:
        """Whether `binding` reads what the table name reads, so the reference can
        stay as written.

        Only on a live connection, where the binding reads the very table the
        name does; a Data Store binding reads a table of another name. A binding
        with a `WHERE` narrows the rows, so it is always kept, and so is one that
        leaves out any column. The SQL is not read to tell whether it can reach a
        left-out column: the database resolves a name in ways a reading of the
        SQL does not (MariaDB reads U+017F, the long s, as `s`), and a whole row can be
        read without naming a column (PostgreSQL's `row_to_json(t)`).
        """
        if not self.use_live_connection or reference != table_name:
            return False

        op = binding.op()
        if isinstance(op, DatabaseTable):
            return op.name == table_name

        return (
            isinstance(op, Project)
            and isinstance(op.parent, DatabaseTable)
            and op.parent.name == table_name
            and all(isinstance(v, Field) and v.rel == op.parent and v.name == k for k, v in op.values.items())
            and set(op.parent.schema.names) == set(op.values)
        )

    def refuse_held_back_in_sql(
        self, parsed: sg.exp.Expression, relations: dict[str, IbisQuery], dropped_by_writer=frozenset()
    ) -> None:
        """Refuse a column in `parsed` that a relation it reads held back.

        Raw SQL reads the relations bound for the reader, so a held-back column
        is missing there. The database would raise a column error, and the card
        would show a retry. This gives the refusal `get_column` gives an
        operation.

        `relations` is keyed by the table name the SQL reads each one as. A name
        matches in any case, as the database reads it. A qualified name is
        checked against the table its qualifier names. An unqualified name that
        the SQL defines itself, as an alias or a CTE column, belongs to no table.
        """
        by_reference = {
            table.alias_or_name: relations[table_reference(table)]
            for table in parsed.find_all(sg.exp.Table)
            if table_reference(table) in relations
        }
        defined = {alias.alias.lower() for alias in parsed.find_all(sg.exp.Alias)}

        for column in parsed.find_all(sg.exp.Column):
            name = column.name
            if not name or (not column.table and name.lower() in defined):
                continue

            reads = (
                [by_reference[column.table]] if column.table in by_reference else list(by_reference.values())
            )
            if any(name.lower() in {c.lower() for c in relation.columns} for relation in reads):
                continue

            for relation in reads:
                if doctype := self.held_back(name, relation, dropped_by_writer):
                    not_permitted.refuse([doctype])

    def _replace_sql_tables(
        self,
        raw_sql: str,
        replace_map: dict[str, str],
        dialect: sg.Dialect | None,
    ) -> str:
        """Swap every reference to a bound table for its permission-filtered select.

        Prepending one CTE per table is shorter, but then the CTE name is the
        collision surface. MariaDB matches CTE names case-insensitively, so a query
        that reads `tabTask` in one place and `tabtask` in another asks for two CTEs
        that MariaDB reads as one, and it refuses the pair. Replacing the reference
        itself needs no name, so no spelling can collide.

        `real_table_refs` decides which references to replace, the same rule the
        bindings were built from. A reference it treats as a CTE has that block's
        columns, not the table's, so binding it would ask the database for
        columns that do not exist.
        """
        if not replace_map:
            return raw_sql

        parsed = sg.parse_one(raw_sql, dialect=dialect)

        # collect first: the replacements have their own table references, and
        # re-reading them would replace a table inside its own binding
        for table_exp in real_table_refs(parsed):
            table_sql = replace_map.get(table_reference(table_exp))
            if table_sql is None:
                continue

            # an unaliased reference keeps the table name as its alias, so a
            # qualified column such as `tabTask`.name still resolves
            alias = table_exp.args.get("alias") or sg.exp.TableAlias(this=table_exp.this.copy())
            subquery = sg.parse_one(table_sql, dialect=dialect).subquery()
            subquery.set("alias", alias)
            # in `(a JOIN b)` sqlglot hangs the joins on `a`; they go with its binding
            for key in ("joins", "laterals", "pivots"):
                if table_exp.args.get(key):
                    subquery.set(key, table_exp.args[key])
            table_exp.replace(subquery)

        return parsed.sql(dialect=dialect)

    def _hide_ctes_from_ibis(self, raw_sql: str, dialect: sg.Dialect | None) -> str:
        """Nest a query that opens with `WITH`, so ibis is handed no top-level CTE.

        ibis 11 clears a parsed statement's `WITH` clause with `args.pop("with")`
        before re-attaching it. sqlglot 28 renamed that key to `with_`, so the clear
        became a no-op and every CTE is written twice. MariaDB rejects the pair:
        `(4004, 'Duplicate query name ... in WITH clause')`.

        Dropping back below sqlglot 28 is not open to us — frappe needs 30. Nesting
        the statement leaves the outer query with no CTE, so ibis re-attaches
        nothing. ibis 12 no longer pops that key at all, so drop this when the
        `ibis-framework` pin moves off 11.
        """
        try:
            parsed = sg.parse_one(raw_sql, dialect=dialect)
        except Exception:
            # not ours to reject: let ibis fail on it the way it always has
            return raw_sql

        if not parsed.ctes:
            return raw_sql

        # nest what was parsed, not the text it came from: the text can have a
        # trailing semicolon, and that would land inside the brackets
        return f"SELECT * FROM ({parsed.sql(dialect=dialect)}) AS {NATIVE_SQL_RELATION}"

    def apply_code(self, code_args):
        code = code_args.code
        adhoc_filters = frappe.as_json(getattr(frappe.local, "insights_adhoc_filters", {}))
        variables = resolve_variables(self.doc.execution_reference)
        # a variable value changes the output as surely as the code does, so it
        # belongs in the key that decides whether the script runs again. So does
        # the user the script runs as
        digest = make_digest(code, adhoc_filters, frappe.as_json(variables), get_permission_user())

        cached_results = None if self.force else get_cached_results(digest)
        if cached_results is not None:
            results = cached_results
        else:
            results = get_code_results(code, variables=variables)
            cache_results(digest, results, cache_expiry=60 * 5)

        # DuckDB (via PyArrow) cannot create tables with NULL-typed columns.
        # PyArrow infers pa.null() for any all-None column regardless of pandas dtype.
        # Casting to pandas StringDtype makes PyArrow emit pa.large_string() instead,
        # which DuckDB accepts while still preserving null values as pd.NA.
        for col in results.columns:
            if results[col].isna().all():
                results[col] = results[col].astype(pd.StringDtype())

        return insights.warehouse.db.create_table(
            digest,
            results,
            temp=True,
            overwrite=True,
        )

    def translate_measure(self, measure):
        if measure.column_name == "count" and measure.aggregation == "count":
            return _one_per_row(self.query).count().name(measure.measure_name)

        if "expression" in measure:
            column = self.evaluate_expression(measure.expression.expression, name=measure.measure_name)
            dtype = self.get_ibis_dtype(measure.data_type)
            column = column.cast(dtype)
        else:
            column = self.get_column(measure.column_name)
            column = self.apply_aggregate(column, measure.aggregation)

        return column.name(measure.measure_name)

    def translate_dimension(self, dimension):
        col = self.get_column(dimension.column_name)

        if dimension.data_type == "Time" and dimension.granularity:
            col = self.apply_time_granularity(col, dimension.granularity)
            return col.name(dimension.dimension_name or dimension.column_name)

        if self.is_date_type(dimension.data_type) and dimension.granularity:
            col = _apply_granularity(col, dimension.granularity, dimension.data_type)
            col = col.cast(self.get_ibis_dtype(dimension.data_type))
        return col.name(dimension.dimension_name or dimension.column_name)

    def is_date_type(self, data_type):
        return data_type in ["Date", "Datetime", "Time"]

    def apply_aggregate(self, column, aggregate_function):
        aggregate = AGGREGATIONS.get(aggregate_function)
        if aggregate is None:
            frappe.throw(f"Aggregate function {aggregate_function} is not supported", QueryRefused)
        return aggregate(column)

    def apply_time_granularity(self, column, granularity):
        supported_granularities = ["second", "minute", "hour"]
        if granularity not in supported_granularities:
            supported = ", ".join(supported_granularities)
            frappe.throw(
                frappe._(
                    "Granularity {0} is not supported for Time columns. Supported granularities: {1}"
                ).format(granularity, supported),
                QueryRefused,
                title=frappe._("Unsupported Granularity"),
            )

        time_string = column.cast("string")
        if granularity == "hour":
            return time_string.substr(0, 2).concat(ibis.literal(":00:00"))
        if granularity == "minute":
            return time_string.substr(0, 5).concat(ibis.literal(":00"))
        if granularity == "second":
            return time_string.substr(0, 8)

        frappe.throw(f"Granularity {granularity} is not supported for Time columns", QueryRefused)

    def evaluate_expression(self, expression, right=None, name=None):
        """`right` is a join's other table and its author's removals. It is named
        `t2`, beside the query being built as `t1`. `name` is the measure the
        expression makes, for the error."""
        expression = expression or ""
        frappe.flags.current_ibis_query = self.query
        try:
            context = expression_context(expression, self.query, get_functions(), right[0] if right else None)
            return exec_with_return(expression, context)
        except ExpressionSyntaxError as e:
            self.refuse_expression(expression, name, e)
        except FRAPPE_ERRORS:
            raise
        except Exception as e:
            self.refuse_expression(expression, name, e, self.reads_missing_column(expression, e, right))
        finally:
            frappe.flags.current_ibis_query = None

    def reads_missing_column(self, expression, error, right=None) -> bool:
        """Whether `error` is a read of a column its table does not have: bare, as
        an attribute or as an item. The context holds only the columns left to the
        reader, so a held-back column is missing here too. It is refused as not
        permitted, as `get_column` refuses it."""
        if isinstance(error, NameError):
            if error.name in called_names(expression):
                return False
            reads = [(self.query, error.name)]
        elif isinstance(error, AttributeError) and isinstance(error.obj, IbisQuery):
            reads = [(error.obj, error.name)]
        elif isinstance(error, IbisTypeError):
            tables = table_names(self.query, right[0] if right else None)
            reads = [
                (tables[table], column)
                for table, column in item_reads(expression)
                if table in tables and column not in tables[table].columns
            ]
        else:
            return False

        relations = [(self.query, self.dropped_by_writer), *([right] if right else [])]
        for relation, dropped_by_writer in relations:
            for table, column in reads:
                if table is relation and (doctype := self.held_back(column, table, dropped_by_writer)):
                    not_permitted.refuse([doctype])
        return bool(reads)

    def refuse_expression(self, expression, name, error, reads_missing_column=False):
        """Throw an expression's failure as the engine's own error, naming the
        cause and the expression. A bare Python error reaches the caller as the
        last line of its traceback, which for a syntax error is `^`. The build
        loop names the operation."""
        if isinstance(error, SyntaxError):
            # RestrictedPython's refusal holds its messages in `msg`, with no position
            detail = "; ".join(error.msg) if isinstance(error.msg, tuple) else error.msg
            cause = f"SyntaxError: {detail}"
            if error.lineno:
                cause += f" at line {error.lineno}, column {error.offset}"
            if underscored := sorted(
                name for name in names_read(expression) if name.startswith("_") and name in self.query.columns
            ):
                cause += f". Read the column as q['{underscored[0]}']"
        elif isinstance(error, ExpressionSyntaxError):
            cause = str(error)
        elif isinstance(error, SignatureValidationError) and error.errors:
            # its own text prints the expression tree of every argument
            failures = (
                (arg, type(value).__name__ if isinstance(value, Expr) else repr(value), pattern.describe())
                for arg, value, pattern in error.errors
            )
            cause = "SignatureValidationError: " + "; ".join(
                f"`{arg}`: {value} is not {pattern}" for arg, value, pattern in failures
            )
        else:
            cause = f"{type(error).__name__}: {error}"
        if name:
            cause = f"Measure '{name}': {cause}"
        if expression.strip():
            cause = f"{cause}. Expression: {expression}"

        frappe.throw(
            html.escape(cause, quote=False),
            UnknownColumn if reads_missing_column else ExpressionSyntaxError,
        )


# the most rows one read gives, whatever page size was asked for
MAX_PAGE_SIZE = 10_000


def clamp(value, lo: int, hi: int) -> int:
    try:
        return max(lo, min(int(value), hi))
    except (TypeError, ValueError):
        return lo


def rows_per_page(page_size) -> int:
    return clamp(page_size, 1, MAX_PAGE_SIZE)


def execute_ibis_query(
    query: IbisQuery,
    page=1,
    page_size=100,
    paginate=True,
    force=False,
    cache=True,
    cache_expiry=3600,
    reference_doctype=None,
    reference_name=None,
):
    if paginate and hasattr(query, "limit"):
        page_size = rows_per_page(page_size)
        page = clamp(page, 1, 10_000)
        offset = (page - 1) * page_size
        query = query.limit(page_size, offset=offset)

    try:
        sql = ibis.to_sql(query)
    except ibis.common.exceptions.OperationNotDefinedError:
        # TODO: throw better error message
        raise

    backend = query.get_backend()
    use_data_store = is_warehouse(backend)
    if not cache:
        return _run_query(query, sql, backend, use_data_store, reference_name, "Off")

    backend_id = backend.db_identity if backend else None
    cache_key = make_digest(sql, backend_id)

    # A reload, a second tab or another reader of the same dashboard asks the
    # same question while it runs. They wait for that run's answer instead of
    # running it again, and hold no data store slot while they wait. They wait
    # no longer than a run may take, which is the data store's limit for a live
    # query too. Only the request that ran it has a time taken.
    ran = {}

    def run():
        ran["time_taken"] = -1
        result, ran["time_taken"] = _run_query(
            query, sql, backend, use_data_store, reference_name, "Forced" if force else "Miss"
        )
        return result

    def stop_if_cancelled():
        if was_cancelled():
            raise_cancelled()

    try:
        result = single_flight(
            # v3 holds the DataFrame itself, which v2's JSON reader cannot read
            f"insights:query_results:v3:{cache_key}",
            run,
            ttl=cache_expiry,
            wait=get_data_store_time_limit(),
            force=force,
            on_wait=yield_data_store_slot,
            check=stop_if_cancelled,
            shared_errors=(QueryTimeout,),
        )
    except QueryTimeout as e:
        if "time_taken" in ran:
            raise
        # the run this request waited on timed out, and its message is not in
        # this request's messages yet
        # nosemgrep - the message is the run's own, translated where it was thrown
        frappe.throw(str(e), QueryTimeout, title=frappe._("Query Timeout"))
    return result, ran.get("time_taken", -1)


def _run_query(query: IbisQuery, sql: str, backend, use_data_store: bool, reference_name, cache_outcome: str):
    time_taken = -1

    with (
        log_failed_execution(sql, reference_name, use_data_store, cache_outcome),
        compiled_once(backend, query, sql),
    ):
        try:
            if use_data_store:
                # a request that waited on another's run gave its slot back
                take_data_store_slot()
                start = time.monotonic()
                with time_limit(backend, get_data_store_time_limit(), cancel_requested(current_request_id())):
                    result = query.execute()
                time_taken = flt(time.monotonic() - start, 3)
            else:
                result, time_taken = _execute_live_query(query)
        except QueryCancelled:
            raise
        except Exception as e:
            if was_cancelled():
                raise_cancelled(e)
            if "max_statement_time" in str(e) or isinstance(e, QueryTimeLimitExceeded):
                frappe.log_error(
                    title="Query execution time exceeded the limit.",
                    message=f"Query: {sql}",
                )
                from insights.insights.doctype.insights_settings.insights_settings import (
                    get_max_execution_time,
                )

                max_time = getattr(e, "seconds", None) or get_max_execution_time()
                frappe.throw(
                    title="Query Timeout",
                    msg=f"Query execution time exceeded the limit of {max_time} seconds. Please try again with a smaller timespan or a more specific filter.",
                    exc=QueryTimeout,
                )
            raise e

    create_execution_log(
        sql,
        time_taken,
        query_name=reference_name,
        data_store=use_data_store,
        cache=cache_outcome,
    )

    if isinstance(result, pd.DataFrame):
        result = result.replace({pd.NaT: None, np.nan: None})

    return result, time_taken


@contextmanager
def compiled_once(backend, query: IbisQuery, sql: str):
    """Let `backend` run `sql` where its `execute` would compile `query` again.

    On a deep pipeline one compile costs as much as the run itself. The
    backend's own `execute` still runs, so the result is converted as ibis
    converts it for that backend.

    `sql` is `ibis.to_sql`'s, which is what `SQLBackend.compile` produces. A
    backend that compiles its own way (BigQuery adds its session dataset)
    compiles again.
    """
    if type(backend).compile is not SQLBackend.compile:
        yield
        return

    previous = vars(backend).get("compile")
    backend_compile = backend.compile

    def compile_once(expr, /, *, limit=None, params=None, **kwargs):
        if limit == "default":
            limit = ibis.options.sql.default_limit
        if expr.op() is query.op() and limit is None and not params:
            return sql
        return backend_compile(expr, limit=limit, params=params, **kwargs)

    backend.compile = compile_once
    try:
        yield
    finally:
        if previous:
            backend.compile = previous
        else:
            del backend.compile


# reject immediately instead of waiting for a slot: a blocked request holds on to a
# web thread, so waiting here is what starves the pool when a dashboard executes all
# of its charts at once. The frontend retries on the 503.
@concurrent_limit(wait_timeout=0)
def _execute_live_query(query: IbisQuery):
    start = time.monotonic()
    with cancellable_live_query(query.get_backend()):
        result = query.execute()
    return result, flt(time.monotonic() - start, 3)


def get_columns_from_schema(schema: ibis.Schema):
    return [
        {
            "name": col,
            "type": to_insights_type(dtype),
            **({"hidden": True} if is_hidden_column(col) else {}),
        }
        for col, dtype in schema.items()
    ]


def to_insights_type(dtype: DataType):
    if dtype.is_string():
        return "String"
    if dtype.is_integer():
        return "Integer"
    if dtype.is_floating():
        return "Decimal"
    if dtype.is_decimal():
        return "Decimal"
    if dtype.is_timestamp():
        return "Datetime"
    if dtype.is_date():
        return "Date"
    if dtype.is_time():
        return "Time"
    if dtype.is_json():
        return "JSON"
    if dtype.is_array():
        return "Array"
    return "String"


def _results_cache_key(cache_key):
    # v2 stores the column names alongside the rows, so the prefix change drops
    # the v1 entries that cannot be read back with their schema intact
    return "insights:query_results:v2:" + cache_key


def cache_results(cache_key, result: pd.DataFrame, cache_expiry=3600):
    # json.dumps writes inf and NaN as tokens orjson refuses to read back
    result = result.replace({np.inf: None, -np.inf: None, np.nan: None, pd.NaT: None})
    payload = {
        "columns": list(result.columns),
        "rows": result.to_dict(orient="records"),
    }
    frappe.cache().set_value(
        _results_cache_key(cache_key),
        frappe.as_json(payload),
        expires_in_sec=cache_expiry,
    )


def get_cached_results(cache_key) -> pd.DataFrame:
    data = frappe.cache().get_value(_results_cache_key(cache_key))
    if not data:
        return None
    payload = frappe.parse_json(data)
    # a result with no rows still has columns, and records alone cannot hold them
    df = pd.DataFrame(payload["rows"], columns=payload["columns"])
    return df.replace({pd.NaT: None, np.nan: None})


def exec_with_return(
    script: str,
    _globals: dict | None = None,
    _locals: dict | None = None,
):
    assert_expression_has_no_io(script, _globals)

    tree = ast.parse(script)

    if not tree.body:
        raise ExpressionSyntaxError("the expression is empty")

    output_expression = script

    last_node = tree.body[-1]
    if isinstance(last_node, ast.Expr):
        output_expression = ast.unparse(last_node)
    elif isinstance(last_node, ast.Assign):
        output_expression = ast.unparse(last_node.value)
    elif isinstance(last_node, ast.AnnAssign | ast.AugAssign):
        output_expression = ast.unparse(last_node.value)

    _globals = {**expression_globals(), **(_globals or {})}
    _locals = _locals or {}

    tree.body.pop()  # remove the last expression
    _script = ast.unparse(tree)
    if _script.strip():
        safe_exec(_script, _globals, _locals)  # nosemgrep
    # `safe_eval` starts with no globals, so frappe's other names need no
    # `NotDefined` stand-in, and a held-back column name stays a NameError
    defined = {name: value for name, value in _globals.items() if not isinstance(value, NotDefined)}
    return safe_eval(output_expression, defined, _locals)  # nosemgrep


def forget_folded_tails() -> None:
    """Clear the last build's folded tails, so one build never reports for another."""
    setattr(frappe.local, PIVOT_TAILS, set())


def _fold_tail_into_others(column_name: str) -> None:
    """Record that a split replaced a tail of this column's values with `Others`."""
    folded = getattr(frappe.local, PIVOT_TAILS, None)
    if folded is None:
        folded = set()
        setattr(frappe.local, PIVOT_TAILS, folded)
    folded.add(column_name)


def folded_a_tail(column_name: str) -> bool:
    """Whether this build's split replaced a tail of `column_name` with `Others`.

    Only the split knows. Whether there was a tail depends on how many distinct
    values the rows had at run time. Also, `isin` keeps a real value named
    `Others` under its own name, so one series can hold both, and the rows
    alone cannot tell which.
    """
    return column_name in (getattr(frappe.local, PIVOT_TAILS, None) or set())


def _whole_tables(relation: IbisQuery, held: set[str], dropped_by_writer: set[str]) -> set[str]:
    """The tables under `relation` whose columns it keeps in full, minus what
    this build held back and what the author removed. Only such a table can
    tell which held-back columns `relation` would have had. A summarize or a
    select above a table keeps only some of its columns."""
    columns = set(relation.columns)
    dropped = held | dropped_by_writer
    whole = set()
    for dt in relation.op().find_topmost(DatabaseTable):
        table = frappe.scrub(strip_schema_prefix(dt.name))
        kept = {name for name in dt.schema.names if held_back_key(table, name) not in dropped}
        if kept <= columns:
            whole.add(table)

    return whole


def _side(relation: IbisQuery, held: set[str], dropped_by_writer: set[str]):
    """A check of whether a name is a column of `relation` as its author sees
    it: its tables' held-back columns count, and a name the author removed does
    not."""
    columns = set(relation.columns)
    tables = _whole_tables(relation, held, dropped_by_writer)
    put_back = held - dropped_by_writer

    def had(column_name: str) -> bool:
        return column_name in columns or any(
            held_back_key(table, column_name) in put_back for table in tables
        )

    return had


def get_ibis_table_name(table: IbisQuery):
    dt = table.op().find_topmost(DatabaseTable)
    if not dt:
        return "right_table"
    return dt[0].name


def sanitize_name(name):
    if not name:
        return name
    return (
        name.strip()
        .replace(" ", "_")
        .replace("-", "_")
        .replace(".", "_")
        .replace("/", "_")
        .replace("(", "_")
        .replace(")", "_")
        .lower()
    )


def publish_script_logs():
    # a run as another user printed data read with their permissions, and the
    # realtime room belongs to the caller
    if get_permission_user() != frappe.session.user:
        return

    # this runs in a finally, so an unguarded raise here would replace the
    # script's own exception - or its result - with a realtime transport error
    try:
        frappe.publish_realtime(
            event="insights_script_log",
            user=frappe.session.user,
            message={
                "user": frappe.session.user,
                # a list, not the `frappe.debug_log` proxy, which serializes as one string
                "logs": list(frappe.local.debug_log),
            },
        )
    except Exception:
        frappe.log_error("Failed to publish script query logs")


def format_script_error(code: str) -> str:
    exc_type, exc_value, tb = sys.exc_info()
    name = getattr(exc_type, "__name__", "Error")
    message = f"{name}: {exc_value}"

    lineno = get_script_line_number(exc_value, tb)
    if not lineno:
        return message

    lines = code.splitlines()
    source = lines[lineno - 1].strip() if 0 < lineno <= len(lines) else ""
    return f"Line {lineno}: {source}\n{message}" if source else f"Line {lineno}\n{message}"


def get_script_line_number(exc_value, tb) -> int | None:
    # RestrictedPython compiles the script under this filename, so its frames are
    # the only ones with a line number that means anything to the author
    for frame in traceback.extract_tb(tb):
        if frame.filename.startswith(SERVER_SCRIPT_FILE_PREFIX):
            return frame.lineno

    # a syntax error never runs, so it has no frame of its own
    if isinstance(exc_value, SyntaxError):
        return exc_value.lineno

    return None


def resolve_variables(query: str) -> dict:
    """The values of the variables stored on `query`.

    Never from the rows of the document being run. `run_doc_method` builds that
    document from the request body, so the caller picks its row names, and a
    secret is stored under a row name.
    """
    from frappe.utils.password import get_decrypted_password

    resolved = {}
    for var in frappe.get_all(
        "Insights Query Variable",
        filters={"parenttype": "Insights Query v3", "parentfield": "variables", "parent": query},
        fields=["name", "variable_name"],
        order_by="idx",
    ):
        value = get_decrypted_password(
            "Insights Query Variable", var.name, "variable_value", raise_exception=False
        )
        # a copied query keeps the variable's name but not its secret value
        if value is None:
            frappe.throw(
                frappe._("Fill in the value of the variable {0} on this query to run it.").format(
                    frappe.bold(var.variable_name)
                ),
                frappe.ValidationError,
                title=frappe._("Variable has no value"),
            )
        resolved[var.variable_name] = value
    return resolved


def get_code_results(code: str, variables: dict | None = None):
    results = []
    frappe.local.debug_log = []

    _locals = {"results": results, **(variables or {})}
    start = time.monotonic()
    try:
        with ensure_rollback(), script_session():
            # built inside `script_session`, because `script_globals` reads `frappe.session.user`
            _, _locals = safe_exec(code, _globals=script_globals(), _locals=_locals)  # nosemgrep
    except Exception:
        # the panel is the only place the script author sees anything, so the
        # error has to land there before it travels on as a request failure
        frappe.log(format_script_error(code))
        raise
    else:
        results = to_dataframe(_locals["results"])
        frappe.log(f"{len(results)} rows in {flt(time.monotonic() - start, 3)}s")
        return results
    finally:
        publish_script_logs()


def to_dataframe(results) -> pd.DataFrame:
    if isinstance(results, pd.DataFrame):
        return results

    if results is None or len(results) == 0:
        # DuckDB cannot hold a table with no columns, so an empty run still needs
        # one. A named column beats the fake row of errors this used to return.
        return pd.DataFrame({"results": pd.Series([], dtype="string")})

    try:
        if isinstance(results, list) and isinstance(results[0], list | tuple):
            return pd.DataFrame.from_records(results)
        return pd.DataFrame(results)
    except (ValueError, TypeError):
        import json as _json

        return pd.DataFrame(_json.loads(frappe.as_json(results)))


@contextmanager
def ensure_rollback():
    hash = frappe.generate_hash(length=4)
    try:
        frappe.db.savepoint(f"save_point_{hash}")
        yield
    finally:
        frappe.db.rollback(save_point=f"save_point_{hash}")
