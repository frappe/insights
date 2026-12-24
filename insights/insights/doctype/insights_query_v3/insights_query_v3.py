# Copyright (c) 2025, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import base64
from contextlib import contextmanager, suppress
from io import BytesIO

import frappe
import ibis
import pandas as pd
import sqlglot
import sqlglot.expressions as sqlglot_exp
import sqlparse
from frappe.model.document import Document
from frappe.utils.password import delete_all_passwords_for
from ibis import _

from insights import standard
from insights.compat import ServiceUnavailableError
from insights.decorators import insights_whitelist
from insights.exceptions import QueryCancelled, QueryRefused, UnknownColumn
from insights.insights.doctype.insights_data_source_v3.ibis.functions import _apply_granularity
from insights.insights.doctype.insights_data_source_v3.ibis_utils import (
    CircularQueryReferenceError,
    IbisQueryBuilder,
    clamp,
    execute_ibis_query,
    get_columns_from_schema,
    is_carried_currency_column,
    is_hidden_column,
)
from insights.insights.doctype.insights_data_source_v3.insights_data_source_v3 import source_type
from insights.insights.query_utils import (
    check_source_workbook,
    extract_query_deps_from_operations,
    find_cycle,
    get_direct_dependencies,
    referenced_queries,
    source_tables,
    sync_query_references,
)
from insights.not_permitted import answers_refusal
from insights.utils import (
    as_text,
    deep_convert_dict_to_dict,
    get_currencies,
    log_failed_execution,
    refuse_delete_while_linked,
)

MAX_PROFILE_VALUES = 1_000

PERIOD_GRAINS = ("year", "fiscal_year", "quarter", "fiscal_quarter", "month")


class InsightsQueryv3(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.types import DF

        from insights.insights.doctype.insights_query_variable.insights_query_variable import (
            InsightsQueryVariable,
        )

        folder: DF.Data | None
        is_builder_query: DF.Check
        is_native_query: DF.Check
        is_script_query: DF.Check
        kept_for_desk: DF.Check
        old_name: DF.Data | None
        operations: DF.JSON | None
        sort_order: DF.Int
        title: DF.Data | None
        use_live_connection: DF.Check
        variables: DF.Table[InsightsQueryVariable]
        workbook: DF.Link
    # end: auto-generated types

    def get_valid_dict(self, *args, **kwargs):
        if isinstance(self.operations, list):
            self.operations = frappe.as_json(self.operations)
        return super().get_valid_dict(*args, **kwargs)

    def as_dict(self, *args, **kwargs):
        from insights.permissions import can_write

        d = super().as_dict(*args, **kwargs)
        d.read_only = not can_write(self)
        d.owner_name = self.owner and frappe.utils.get_fullname(self.owner)
        return d

    def before_rename(self, old_name, new_name, merge=False):
        standard.guard_member(self)

    def after_rename(self, old_name, new_name, merge=False):
        standard.export_member(self)

    def on_trash(self):
        standard.guard_member(self)
        if not (self.flags.force_delete or standard.deleted_with_workbook(self)):
            refuse_delete_while_linked(self, taken=("Insights Alert", "Insights Query Reference"))
            self.refuse_delete_while_an_alert_message_reads_it()

        for alert in frappe.get_all("Insights Alert", filters={"query": self.name}, pluck="name"):
            frappe.delete_doc("Insights Alert", alert, force=True, ignore_permissions=True)

        # Remove all edges referencing or referenced by this query
        frappe.db.delete("Insights Query Reference", {"query": self.name})
        frappe.db.delete("Insights Query Reference", {"ref_query": self.name})

        # Clean up empty folders
        if self.folder:
            self.cleanup_empty_folder(self.folder)

    def refuse_delete_while_an_alert_message_reads_it(self):
        """An alert whose message reads this query would fail every send.
        Frappe reports the row as its alert, which `on_trash` deletes only when
        this is the alert's own query, so the link check above lets it pass."""
        from frappe.model.delete_doc import raise_link_exists_exception

        for alert in frappe.get_all(
            "Insights Alert Query",
            filters={"query": self.name, "parenttype": "Insights Alert"},
            pluck="parent",
        ):
            if frappe.db.get_value("Insights Alert", alert, "query") != self.name:
                raise_link_exists_exception(self, "Insights Alert", alert)

    def after_delete(self):
        standard.export_member(self)
        delete_variable_secrets(self.variables)

    def validate(self):
        from insights.permissions import check_trusted_code_author

        standard.guard_member(self)
        before = self.get_doc_before_save()
        check_trusted_code_author([(self.title, self.operations, before and before.operations)])
        self._validate_no_circular_dependency()
        self._validate_referenced_queries()

    def _validate_referenced_queries(self):
        """A query may only reference a query of its own workbook that its author can read.

        Read access is checked for a newly added reference only, so an existing
        one stays saveable by anyone who may already read this query.
        """
        from insights.permissions import check_referenced_query_access

        before = self.get_doc_before_save()
        existing = referenced_queries(before.operations) if before else set()
        for dep in referenced_queries(self.operations):
            if dep not in existing:
                check_referenced_query_access(dep)
            check_source_workbook(self.workbook, dep)

    def _validate_no_circular_dependency(self):
        """Raise an error if the current operations would create a circular query reference."""
        operations = frappe.parse_json(self.operations) or []
        new_direct_deps = extract_query_deps_from_operations(operations)

        if not new_direct_deps:
            return

        cycle = find_cycle(self.name, new_direct_deps)
        if cycle:
            path_str = " → ".join(
                f'"{frappe.db.get_value("Insights Query v3", q, "title") or q}"' for q in cycle
            )
            frappe.throw(
                f"Circular query reference detected: {path_str}",
                exc=CircularQueryReferenceError,
            )

    def on_update(self):
        standard.export_member(self)
        before = self.get_doc_before_save()
        if before:
            kept = {variable.name for variable in self.variables}
            delete_variable_secrets([variable for variable in before.variables if variable.name not in kept])
        sync_query_references(self.name, self.operations)

    def cleanup_empty_folder(self, folder_name):
        """Delete folder if it has no queries or charts"""
        if not frappe.db.exists("Insights Folder", folder_name):
            return

        folder = frappe.get_doc("Insights Folder", folder_name)
        folder_type = folder.type

        # Check if any queries/charts still use this folder
        if folder_type == "query":
            has_items = frappe.db.exists("Insights Query v3", {"folder": folder_name})
        else:
            has_items = frappe.db.exists("Insights Chart v3", {"folder": folder_name})

        if not has_items:
            frappe.delete_doc("Insights Folder", folder_name, force=True, ignore_permissions=True)

    def get_source_tables(self):
        """Collect all leaf table references from this query and its transitive dependencies.

        Which tables a query reads is a forward question, so each row answers its
        own.
        """
        return source_tables(self.name, self.operations)

    @property
    def execution_reference(self):
        """The query an execution log made by this document names.

        A chart runs through a query document that is never saved, so the log
        would name a query nobody can look up. It points at the source query
        instead, the one with reference rows, which is how the data store learns
        that a table is still being read.
        """
        return self.flags.execution_reference or self.name

    def build(
        self, active_operation_idx=None, use_live_connection=None, force=False, import_if_not_exists=True
    ):
        return self.get_builder(active_operation_idx, use_live_connection, force, import_if_not_exists).query

    def get_builder(
        self, active_operation_idx=None, use_live_connection=None, force=False, import_if_not_exists=True
    ) -> IbisQueryBuilder:
        """The builder after building this query. A caller that names a column
        needs it, because `get_column` refuses a held-back name."""
        builder = IbisQueryBuilder(self, active_operation_idx)
        builder.use_live_connection = (
            use_live_connection if use_live_connection is not None else self.use_live_connection
        )
        # a script runs while the query is built, so only the builder can skip its cache
        builder.force = force
        builder.import_if_not_exists = import_if_not_exists
        if builder.build() is None:
            frappe.throw(frappe._("Failed to build query"), QueryRefused)

        return builder

    @property
    def interface(self):
        """The editor this query was written in.

        A row that names none of them is a builder query, the same answer the
        client gives a query saved before the flags existed.
        """
        if self.is_native_query:
            return "sql"
        if self.is_script_query:
            return "script"
        return "builder"

    @property
    def source_type(self):
        """The kind of database this query reads, `unknown` unless it reads one.

        A query has no data source link. The source sits on each operation, and a
        pipeline may join two of them.
        """
        sources = self.read_sources()
        if len(sources) != 1:
            return "unknown"

        source = frappe.db.get_value(
            "Insights Data Source v3", sources.pop(), ["database_type", "is_site_db"], as_dict=True
        )
        if not source:
            return "unknown"
        return source_type(source.database_type, source.is_site_db)

    def read_sources(self) -> set[str]:
        """The data sources of every table this query reads, its references included."""
        return {ref["data_source"] for ref in self.get_source_tables()}

    def capture_failure(self, exc: Exception):
        """Report that a run failed, and what kind of failure it was.

        Nothing else about it leaves the site: the SQL, the message and the names
        of columns and tables all stay here.
        """
        from insights.telemetry import caller, capture, error_kind

        if isinstance(exc, ServiceUnavailableError | QueryCancelled):
            # the server was too busy to start the run, and the client retries
            # it, or the reader left and asked it to stop
            return

        with suppress(Exception):  # nosemgrep - telemetry never fails the run it reports on
            capture(
                "query_failed",
                interface=self.interface,
                error_kind=error_kind(exc),
                data_store=not self.use_live_connection,
                source_type=self.source_type,
                caller=caller(),
            )

    @frappe.whitelist()
    def execute(
        self,
        active_operation_idx: int | None = None,
        adhoc_filters: dict | None = None,
        force: bool = False,
        page: int = 1,
        page_size: int = 100,
        import_if_not_exists: bool = True,
        include_sql: bool = True,
    ):
        """Run this query and answer with its rows.

        Every surface's run arrives here: the builder, the SQL and script
        editors, and the query a chart mints from its config. So this method
        reports a failure once, and the failure travels on unchanged.

        A Data Store run of a table not stored yet reads an empty table and
        queues its import. Without `import_if_not_exists` it raises
        `TableNotStored` instead.

        `sql` is the compiled query the builder shows. A deep pipeline takes as
        long to compile as to run, so a caller that never shows it passes
        `include_sql=False` and the answer has no `sql`.
        """
        try:
            return self._run(
                active_operation_idx,
                adhoc_filters,
                force,
                page,
                page_size,
                import_if_not_exists,
                include_sql,
            )
        except Exception as e:
            self.capture_failure(e)
            raise

    def _run(
        self,
        active_operation_idx: int | None = None,
        adhoc_filters: dict | None = None,
        force: bool = False,
        page: int = 1,
        page_size: int = 100,
        import_if_not_exists: bool = True,
        include_sql: bool = True,
    ):
        # a Data Store read a writer refuses is refused here, when the build opens the store
        with (
            set_adhoc_filters(adhoc_filters),
            log_failed_execution(
                query_name=self.execution_reference, data_store=not self.use_live_connection
            ),
        ):
            ibis_query = self.build(
                active_operation_idx, force=force, import_if_not_exists=import_if_not_exists
            )

        results, time_taken = execute_ibis_query(
            ibis_query,
            page=page,
            page_size=page_size,
            force=force,
            cache_expiry=60 * 10,
            reference_doctype=self.doctype,
            reference_name=self.execution_reference,
        )
        results = results.to_dict(orient="records")

        columns = get_columns_from_schema(ibis_query.schema())

        carried = [c["name"] for c in columns if is_carried_currency_column(c["name"])]
        codes = {row[name] for name in carried for row in results}

        sql = None
        with suppress(Exception):  # nosemgrep - a display hint; without it the result reads as not aggregated
            for op in frappe.parse_json(self.operations) or []:
                if op.get("type") == "sql" and op.get("raw_sql"):
                    sql = op.get("raw_sql")
                    break

        return {
            **({"sql": ibis.to_sql(ibis_query)} if include_sql else {}),
            "columns": columns,
            "rows": results,
            "currency_symbols": get_currencies(codes),
            "time_taken": time_taken,
            "is_aggregated_sql": _sql_has_group_by(sql) if sql else False,
        }

    @insights_whitelist()
    def format(self, raw_sql: str):
        if not raw_sql or not self.is_native_query:
            return raw_sql

        return sqlparse.format(str(raw_sql), reindent=True, keyword_case="upper")

    @insights_whitelist()
    def get_count(self, active_operation_idx: int | None = None, adhoc_filters: dict | None = None):
        """The authoring client's endpoint for `count_rows`.

        The `Insights User` role belongs to the endpoint a client reaches, not to
        the computation behind it: a surface that settled its own read before it
        counts anything calls the plain method instead.
        """
        return self.count_rows(active_operation_idx, adhoc_filters)

    def count_rows(
        self,
        active_operation_idx: int | None = None,
        adhoc_filters: dict | None = None,
        force: bool = False,
    ):
        """How many rows the query has, which is `execute`'s other half.

        `force` for the same reason `execute` takes one: the count and the rows
        are one answer, and they hash to different cache keys, so a caller that
        forces the rows and not the count can print a page of fresh rows under a
        stale total.
        """
        with set_adhoc_filters(adhoc_filters):
            ibis_query = self.build(active_operation_idx, force=force)

        count_query = ibis_query.aggregate(count=_.count())
        count_results, _time_taken = execute_ibis_query(
            count_query,
            force=force,
            cache_expiry=60 * 5,
            reference_doctype=self.doctype,
            reference_name=self.execution_reference,
        )
        total_count = count_results.values[0][0]
        return int(total_count)

    @insights_whitelist()
    def download_results(
        self, format: str = "csv", active_operation_idx: int | None = None, adhoc_filters: dict | None = None
    ):
        """Download this query's rows as a file, if `can_export` allows it. A
        View's drill download checks the same."""
        from insights.permissions import can_export

        if not can_export(self):
            frappe.throw(
                frappe._("You are not allowed to download this data. Contact your administrator."),
                frappe.PermissionError,
            )

        return self.export_rows(format, active_operation_idx, adhoc_filters)

    def export_rows(
        self, format: str = "csv", active_operation_idx: int | None = None, adhoc_filters: dict | None = None
    ):
        """This query's rows as the text of a file, capped at the site's `max_export_rows`.

        Checks no permission; the caller checks `can_export`.
        """
        with set_adhoc_filters(adhoc_filters):
            ibis_query = self.build(active_operation_idx)

        hidden = [col for col in ibis_query.columns if is_hidden_column(col)]
        if hidden:
            ibis_query = ibis_query.drop(*hidden)

        import ibis.expr.datatypes as dt

        decimal_casts = {
            col: ibis_query[col].cast("float64")
            for col in ibis_query.columns
            if isinstance(ibis_query[col].type(), dt.Decimal)
        }
        if decimal_casts:
            ibis_query = ibis_query.mutate(**decimal_casts)

        max_export_rows = frappe.db.get_single_value("Insights Settings", "max_export_rows")
        if max_export_rows and hasattr(ibis_query, "limit"):
            ibis_query = ibis_query.limit(max_export_rows)

        results, _ = execute_ibis_query(
            ibis_query,
            cache=False,
            paginate=False,
            reference_doctype=self.doctype,
            reference_name=self.name,
        )

        results = as_text(results)
        if format == "excel":
            output = BytesIO()
            results.to_excel(output, index=False, engine="openpyxl")
            excel_data = output.getvalue()
            return base64.b64encode(excel_data).decode("utf-8")
        else:
            return results.to_csv(index=False)

    @insights_whitelist()
    @answers_refusal(list)
    def get_distinct_column_values(
        self,
        column_name: str,
        active_operation_idx: int | None = None,
        search_term: str | None = None,
        limit: int = 20,
        adhoc_filters: dict | None = None,
        granularity: str | None = None,
    ):
        """The Builder's endpoint for `distinct_column_values`, checked like
        `get_count`. It answers a refusal as a View's picker does."""
        return self.distinct_column_values(
            column_name, active_operation_idx, search_term, limit, adhoc_filters, granularity
        )

    def distinct_column_values(
        self,
        column_name: str,
        active_operation_idx: int | None = None,
        search_term: str | None = None,
        limit: int = 20,
        adhoc_filters: dict | None = None,
        granularity: str | None = None,
        cache_expiry: int | None = None,
    ):
        """The values a picker lists for `column_name`. With `granularity`, the
        periods it has rows in instead, as each period's first day, newest first.
        A date picker lists those and labels them itself, so `search_term` does
        not narrow them, and `limit` is lifted to 500, so a long year list never
        offers a year whose quarters were cut off."""
        with set_adhoc_filters(adhoc_filters):
            builder = self.get_builder(active_operation_idx)
        column_name = builder.get_column(column_name).get_name()

        if granularity:
            if granularity not in PERIOD_GRAINS:
                frappe.throw(
                    frappe._("A date filter lists periods by {0}, not {1}").format(
                        ", ".join(PERIOD_GRAINS), granularity
                    ),
                    QueryRefused,
                )
            if not (
                builder.query[column_name].type().is_date()
                or builder.query[column_name].type().is_timestamp()
            ):
                frappe.throw(frappe._("Only a Date or Datetime column has periods"), QueryRefused)
            # far fewer distinct days than rows to move to their period
            days = builder.query.select(column_name).filter(_[column_name].notnull()).distinct()
            values_query = (
                days.select(_apply_granularity(days[column_name], granularity))
                .distinct()
                .order_by(ibis.desc(column_name))
                .head(max(limit, 500))
            )
        else:
            values_query = _searched_values(builder.query, column_name, search_term).head(limit)
        result, _time_taken = execute_ibis_query(
            values_query,
            # periods follow new rows as charts do, other values change rarely
            cache_expiry=cache_expiry or (60 * 10 if granularity else 24 * 60 * 60),
            reference_doctype=self.doctype,
            reference_name=self.name,
        )
        return result[column_name].tolist()

    def column_value_states(
        self,
        column_name: str,
        search_term: str | None = None,
        limit: int = 20,
        adhoc_filters: dict | None = None,
    ) -> list[dict]:
        """Every value of `column_name`, each `possible` when `adhoc_filters`
        leave rows for it and `excluded` when they leave none.

        Possible values come first, so an excluded one never pushes a possible
        one out of the list. They are the list `distinct_column_values` gives
        under the filters. Only when that list leaves room are the rest looked
        up, without the filters and outside the values already listed. One
        query that tests every value against the filtered ones makes the
        database collect the column's whole distinct set before it can cut the
        list: 14 to 28 s against under 0.3 s for these two, on a million rows
        with 200,000 values."""
        # under other filters a value's state follows the rows, as periods do
        possible = self.distinct_column_values(
            column_name,
            search_term=search_term,
            limit=limit,
            adhoc_filters=adhoc_filters,
            cache_expiry=60 * 10 if adhoc_filters else None,
        )
        states = [{"value": value, "state": "possible"} for value in possible]
        if not adhoc_filters or len(possible) >= limit:
            return states

        builder = self.get_builder()
        column_name = builder.get_column(column_name).get_name()
        rest = builder.query
        if possible:
            rest = rest.filter(~rest[column_name].isin(possible))
        excluded_query = _searched_values(rest, column_name, search_term).head(limit - len(possible))
        result, _time_taken = execute_ibis_query(
            excluded_query,
            cache_expiry=60 * 10,
            reference_doctype=self.doctype,
            reference_name=self.name,
        )
        return states + [{"value": value, "state": "excluded"} for value in result[column_name].tolist()]

    @insights_whitelist()
    @answers_refusal(lambda: None)
    def get_column_range(
        self,
        column_name: str,
        active_operation_idx: int | None = None,
        adhoc_filters: dict | None = None,
    ):
        """The authoring client's endpoint for `column_range`, gated like `get_count`."""
        return self.column_range(column_name, active_operation_idx, adhoc_filters)

    def column_range(
        self,
        column_name: str,
        active_operation_idx: int | None = None,
        adhoc_filters: dict | None = None,
    ) -> list | None:
        """The smallest and largest a numeric column goes, as [min, max].

        What a number filter lists to pick from. A fixed list of round numbers
        lists 1,000 for a column of percentages and nothing at all for a column
        of revenues, so the column is asked instead.
        """
        with set_adhoc_filters(adhoc_filters):
            builder = self.get_builder(active_operation_idx)

        column = builder.get_column(column_name)
        range_query = builder.query.aggregate(min=column.min(), max=column.max())
        result, _time_taken = execute_ibis_query(
            range_query,
            cache_expiry=24 * 60 * 60,
            reference_doctype=self.doctype,
            reference_name=self.name,
        )
        # `tolist` for the reason `distinct_column_values` ends with it: a frame
        # hands back the column's own scalar type, and an integer column's is one
        # the response cannot serialize. A float column's subclasses `float`, so
        # the whole feature works on prices and fails on quantities.
        low, high = result["min"].tolist()[0], result["max"].tolist()[0]
        if low is None or high is None:
            return None
        return [low, high]

    @insights_whitelist()
    def profile_column(
        self, column_name: str, by: str | None = None, limit: int = 20, force: bool = False
    ) -> dict:
        """What the values of `column_name` look like, for an agent that is still asking questions.

        Answers the row count, the null count, the distinct count, the smallest
        and largest value, and the `limit` most frequent values with their share
        of all rows. With `by`, it also answers `coverage`: the share of rows with
        a value in `column_name`, for each of the `limit` most frequent values of `by`.

        It accepts GET, so it never imports: a Data Store table that is not
        stored refuses it with `TableNotStored`.
        """
        builder = self.get_builder(force=force, import_if_not_exists=False)
        limit = clamp(limit, 1, MAX_PROFILE_VALUES)

        def column(name):
            # `get_column` also answers a stored name that drifted, such as the one
            # column ending in `_<name>`. A name the agent typed is exact
            resolved = builder.get_column(name)
            if resolved.get_name() != name:
                frappe.throw(frappe._("Column {0} does not exist in the table").format(name), UnknownColumn)
            return resolved

        selected = {"value": column(column_name)}
        if by:
            selected["group"] = column(by)
        table = builder.query.select(**selected)

        [summary] = self.run_records(
            table.aggregate(
                row_count=_.count(),
                null_count=_.count() - table.value.count(),
                distinct_count=table.value.nunique(),
                min=table.value.min(),
                max=table.value.max(),
            ),
            force,
        )
        row_count = summary["row_count"]

        top_values = self.run_records(
            table.filter(table.value.notnull())
            .group_by("value")
            .aggregate(count=_.count())
            .order_by([ibis.desc("count"), "value"])
            .limit(limit),
            force,
        )
        profile = {
            "column": column_name,
            **summary,
            "top_values": [
                {"value": row["value"], "count": row["count"], "share": share(row["count"], row_count)}
                for row in top_values
            ],
        }
        if not by:
            return profile

        coverage = self.run_records(
            table.group_by("group")
            .aggregate(row_count=_.count(), non_null_count=table.value.count())
            .order_by([ibis.desc("row_count"), "group"])
            .limit(limit),
            force,
        )
        profile["by"] = by
        profile["coverage"] = [
            {
                "value": row["group"],
                "row_count": row["row_count"],
                "non_null_count": row["non_null_count"],
                "share": share(row["non_null_count"], row["row_count"]),
            }
            for row in coverage
        ]
        return profile

    def run_records(self, query, force: bool) -> list[dict]:
        results, _time_taken = execute_ibis_query(
            query,
            paginate=False,
            force=force,
            cache_expiry=60 * 10,
            reference_doctype=self.doctype,
            reference_name=self.execution_reference,
        )
        return results.to_dict(orient="records")

    @insights_whitelist()
    @answers_refusal(list)
    def get_columns_for_selection(self, active_operation_idx: int | None = None):
        ibis_query = self.build(active_operation_idx)
        return [c for c in get_columns_from_schema(ibis_query.schema()) if not c.get("hidden")]

    def evaluate_alert_expression(self, expression):
        # force the build, as the alert message's rows and count do. `cache=False`
        # below skips only the SQL cache, not a script's cached output
        builder = self.get_builder(force=True)
        filter_expression = builder.evaluate_expression(expression)
        ibis_query = builder.query.filter(filter_expression)
        ibis_query = ibis_query.limit(1)
        results, _ = execute_ibis_query(
            ibis_query,
            cache=False,
            reference_doctype=self.doctype,
            reference_name=self.name,
        )
        return bool(len(results))

    def execute_for_alert(self, expression, page_size, rows_when_unmet=False):
        """How many rows there are and whether any meets `expression`, from one
        aggregate, then the first `page_size` rows if the alert sends.

        An alert used to run the query for the condition, the rows and the
        count, and a query that takes a minute then outlasts the job's timeout.
        An alert whose condition is not met now runs it once, and one that
        sends runs it twice, from one build. Window columns would carry all
        three in one statement, but they make the database hold every row
        before the limit: ten times slower over two million rows.
        """
        try:
            builder = self.get_builder(force=True)
            query = builder.query
            # As a column, the condition may be anything `filter` took: a row
            # test, a reduction over the query such as `count() > 10`, or one
            # over another table, which becomes a subquery. `aggregate` refuses
            # the last.
            query_meets = query.mutate(alert_meets=builder.evaluate_expression(expression))
            summary = query_meets.aggregate(count=_.count(), meets=query_meets["alert_meets"].any())
            totals, _time_taken = execute_ibis_query(
                summary,
                cache=False,
                reference_doctype=self.doctype,
                reference_name=self.execution_reference,
            )
            count = int(totals["count"].iloc[0])
            meets = totals["meets"].iloc[0]
            # no row meets a condition, whatever it says about an empty result
            condition_met = count > 0 and bool(pd.notna(meets) and meets)

            rows = self.read_rows(query, page_size) if condition_met or rows_when_unmet else []
        except Exception as e:
            self.capture_failure(e)
            raise

        return frappe._dict(count=count, condition_met=condition_met, rows=rows)

    def execute_rows_for_alert(self, page_size):
        """The first `page_size` rows, in one statement. A query an alert's
        message reads has no condition to test."""
        try:
            return self.read_rows(self.get_builder(force=True).query, page_size)
        except Exception as e:
            self.capture_failure(e)
            raise

    def read_rows(self, query, page_size):
        """The first `page_size` rows of a built query, read fresh, for an alert."""
        results, _time_taken = execute_ibis_query(
            query,
            page_size=page_size,
            cache=False,
            reference_doctype=self.doctype,
            reference_name=self.execution_reference,
        )
        return results.to_dict(orient="records")

    @insights_whitelist()
    def export(self):
        from insights.permissions import check_referenced_query_access

        query = {
            "version": "1.0",
            "timestamp": frappe.utils.now(),
            "type": "Query",
            "name": self.name,
            "doc": {
                "name": self.name,
                "title": self.title,
                "workbook": self.workbook,
                "use_live_connection": self.use_live_connection,
                "is_script_query": self.is_script_query,
                "is_builder_query": self.is_builder_query,
                "is_native_query": self.is_native_query,
                "operations": frappe.parse_json(self.operations),
            },
            "dependencies": {
                "queries": {},
            },
        }

        linked_queries = get_direct_dependencies(self.name)
        for q in linked_queries:
            # `on_trash` drops the edge rows but not the operations that name the
            # query, so a deleted reference is a name that resolves to nothing.
            if not frappe.db.exists("Insights Query v3", q):
                continue

            # export() recurses, so this covers the whole dependency tree
            check_referenced_query_access(q)
            exported_query = frappe.get_doc("Insights Query v3", q).export()
            query["dependencies"]["queries"][q] = exported_query

        return query

    @insights_whitelist()
    def duplicate(self):
        # `self` is built from the request body (`insights.api.run_doc_method`),
        # so the copy is made from the stored row. `variables` is `no_copy` for
        # its secrets, but a copy keeps the rows, so the other `no_copy` field
        # is cleared here instead.
        stored = frappe.get_doc(self.doctype, self.name)
        new_query = frappe.copy_doc(stored)
        new_query.title = f"{stored.title} (Copy)"
        new_query.kept_for_desk = 0
        new_query.old_name = None
        new_query.insert()
        return new_query.name

    @insights_whitelist(role="Insights Admin", methods=["POST"])
    def refresh_stored_tables(self):
        """Import all source tables used in this query to the data store"""
        tables = self.get_source_tables()
        if not tables:
            frappe.throw("No tables found in the query to import")

        imported_count = 0
        for table in tables:
            data_source = table.get("data_source")
            table_name = table.get("table_name")
            if data_source and table_name:
                from insights.insights.doctype.insights_table_v3.insights_table_v3 import get_table_name

                table_doc_name = get_table_name(data_source, table_name)
                if frappe.db.exists("Insights Table v3", table_doc_name):
                    table_doc = frappe.get_doc("Insights Table v3", table_doc_name)
                    table_doc.import_to_warehouse()
                    imported_count += 1

        return {"message": f"Importing {imported_count} table(s) to data store", "count": imported_count}


def share(part, whole) -> float | None:
    return part / whole if whole else None


def delete_variable_secrets(variables) -> None:
    """Delete the stored values of `variables`. frappe deletes the secrets of a
    deleted document, but never those of a child row, on delete or on save."""
    for variable in variables:
        delete_all_passwords_for(variable.doctype, variable.name)


def _sql_has_group_by(sql: str) -> bool:
    """Return True if SQL contains a GROUP BY
    anywhere in its AST (including CTEs and subqueries that the outer SELECT reads).

    Uses sqlglot to parse the SQL so that GROUP BY inside string literals or
    comments is correctly ignored. Falls back to False on any parse error.

    The only residual false positive is a GROUP BY that appears exclusively
    inside a WHERE … IN (subquery) used for deduplication — negligible in
    practice for analytics SQL (DISTINCT is used instead).
    """
    try:
        statements = sqlglot.parse(sql)
        if statements:
            stmt = statements[-1]
            if stmt is not None and stmt.find(sqlglot_exp.Group) is not None:
                return True
    except Exception:
        pass  # nosemgrep - SQL that does not parse is read as having no GROUP BY
    return False


def already_in_workbook(query_name, workbook) -> bool:
    """Whether `query_name` is a query the target workbook already holds.

    A reference that resolves here needs no copy, and the copy would be a second
    row for one query. The file cannot answer this: it keeps the exporting
    site's workbook name, and `autoname` makes those a bare counter, so every
    site has a workbook "1". Ask the row.
    """
    if not query_name:
        return False

    return frappe.db.get_value("Insights Query v3", query_name, "workbook") == workbook


def import_query(query, workbook, id_map=None):
    """Copy an exported query into `workbook`, references and all.

    The dependencies go in first, so the query is inserted already naming the
    copies that replace them. It is never stored naming the exporting site's
    queries, which is a state `validate` would read as the real one.

    `export` nests, so a query two branches both build on appears once per branch.
    `id_map` is shared down the recursion, so it is imported once.
    """
    from insights.insights.doctype.insights_workbook.insights_workbook import (
        _rewrite_query_references,
    )
    from insights.permissions import check_trusted_code_author

    query = frappe.parse_json(query)
    query = deep_convert_dict_to_dict(query)

    if id_map is None:
        check_trusted_code_author(
            [(q.doc.title, q.doc.operations, None) for q in imported_queries(query, workbook)]
        )

    id_map = {} if id_map is None else id_map
    for name, dependency in ((query.get("dependencies") or {}).get("queries") or {}).items():
        if name in id_map or already_in_workbook(name, workbook):
            continue
        id_map[name] = import_query(dependency, workbook, id_map)

    new_query = frappe.new_doc("Insights Query v3")
    new_query.update(query.doc)
    new_query.workbook = workbook
    new_query.operations = _rewrite_query_references(query.doc.operations, id_map)

    if not hasattr(new_query, "sort_order") or new_query.sort_order is None:
        max_sort_order = (
            frappe.db.get_value(
                "Insights Query v3",
                filters={"workbook": workbook},
                fieldname="max(sort_order)",
            )
            or -1
        )
        new_query.sort_order = max_sort_order + 1

    new_query.insert()

    return new_query.name


def imported_queries(query, workbook):
    """`query` and every query its file includes that `import_query` copies into `workbook`."""
    yield query
    for name, dependency in ((query.get("dependencies") or {}).get("queries") or {}).items():
        if not already_in_workbook(name, workbook):
            yield from imported_queries(dependency, workbook)


def _searched_values(query, column_name: str, search_term: str | None = None):
    """The distinct values of `column_name` a picker lists, narrowed by `search_term`."""
    return (
        query.select(column_name)
        .filter(_[column_name].notnull() if not search_term else _[column_name].ilike(f"%{search_term}%"))
        .distinct()
    )


@contextmanager
def set_adhoc_filters(filters):
    # If frappe.local.insights_adhoc_filters exists but is None, getattr returns None.
    # We must ensure it's a dict.
    current = getattr(frappe.local, "insights_adhoc_filters", None)
    frappe.local.insights_adhoc_filters = filters or current or {}
    yield
    frappe.local.insights_adhoc_filters = None
