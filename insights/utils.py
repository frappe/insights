# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import pathlib
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING

import chardet
import frappe
from frappe.model.base_document import BaseDocument
from frappe.query_builder.functions import Cast_
from frappe.website.page_renderers.template_page import TemplatePage

from insights.compat import ServiceUnavailableError
from insights.hooks import insights_path

if TYPE_CHECKING:
    import pandas as pd


def get_app_url(path: str = "") -> str:
    return f"/{insights_path}{path}"


class DoctypeBase(BaseDocument):
    doctype: str

    @classmethod
    def get_name(cls, *args, **kwargs):
        return frappe.db.exists(cls.doctype, args[0] if len(args) > 0 else kwargs)

    @classmethod
    def exists(cls, *args, **kwargs):
        return cls.get_name(*args, **kwargs) is not None

    @classmethod
    def get_doc(cls, *args, **kwargs) -> "DoctypeBase":
        return frappe.get_doc(cls.doctype, args[0] if len(args) > 0 else kwargs)

    @classmethod
    def get_cached_doc(cls, *args, **kwargs) -> "DoctypeBase":
        return frappe.get_cached_doc(cls.doctype, args[0] if len(args) > 0 else kwargs)

    @classmethod
    def new_doc(cls, **kwargs) -> "DoctypeBase":
        new_doc = frappe.new_doc(cls.doctype)
        new_doc.update(kwargs)
        return new_doc

    @classmethod
    def get_or_create_doc(cls, *args, **kwargs) -> "DoctypeBase":
        name = cls.get_name(*args, **kwargs)
        if name:
            return cls.get_doc(name)
        else:
            return cls.new_doc(**kwargs)

    @classmethod
    def get_value(cls, *args, **kwargs):
        return frappe.db.get_value(cls.doctype, *args, **kwargs)

    @classmethod
    def delete_doc(cls, name):
        return frappe.delete_doc(cls.doctype, name)


class InsightsDataSourcev3(DoctypeBase):
    doctype = "Insights Data Source v3"


class InsightsTablev3(DoctypeBase):
    doctype = "Insights Table v3"


class DocShare(DoctypeBase):
    doctype = "DocShare"


class File(DoctypeBase):
    doctype = "File"


class InsightsSettings:
    @classmethod
    def get(cls, key):
        return frappe.db.get_single_value("Insights Settings", key)


def deep_convert_dict_to_dict(d):
    if isinstance(d, dict):
        new_dict = frappe._dict()
        for k, v in d.items():
            new_dict[k] = deep_convert_dict_to_dict(v)
        return new_dict

    if isinstance(d, list):
        new_list = []
        for v in d:
            new_list.append(deep_convert_dict_to_dict(v))
        return new_list

    return d


def json_like(column, pattern: str):
    """`column LIKE pattern` for a JSON column.

    PostgreSQL has no LIKE on `json`, so the column is matched as text. Frappe filters cast it
    only from frappe#42794 on, so a JSON column is filtered with this and `frappe.qb`. The match
    is case-sensitive on both databases, as MariaDB's JSON collation is binary.
    """
    return Cast_(column, "varchar").like(pattern)


def json_text(value) -> str:
    """A JSON column's value as text. PostgreSQL's driver returns a `json` column parsed."""
    if value is None:
        return ""
    return value if isinstance(value, str) else frappe.as_json(value)


def full_names(users) -> dict[str, str]:
    """The full name of each of `users`, in one query. A user without one is named by their ID."""
    if not users:
        return {}
    rows = frappe.get_all("User", filters={"name": ("in", list(users))}, fields=["name", "full_name"])
    return {row.name: row.full_name or row.name for row in rows}


def refuse_delete_while_linked(doc, taken: tuple[str, ...]) -> None:
    """Refuse a delete frappe's link check will refuse, before `on_trash` changes anything.

    frappe asks after `on_trash`, and a refusal there leaves every change the
    hook made to whoever commits next. `taken` names the doctypes the hook
    deletes or rewrites itself, so their links never refuse.
    """
    from frappe.model.delete_doc import (
        get_dynamic_linked_docs,
        get_linked_docs,
        raise_link_exists_exception,
    )

    for link in (*get_linked_docs(doc), *get_dynamic_linked_docs(doc)):
        if link["reference_doctype"] not in taken:
            raise_link_exists_exception(
                doc, link["reference_doctype"], link["reference_docname"], link.get("at_position", "")
            )


def create_execution_log(sql, time_taken=0, query_name=None, data_store=False, cache=None, error=None):
    log = {
        "doctype": "Insights Query Execution Log",
        "time_taken": time_taken,
        "query": query_name,
        "sql": sql,
        "data_store": data_store,
        "cache": cache,
    }
    if error:
        from insights.insights.doctype.insights_data_source_v3.connectors.duckdb import refused_by_writer

        # the error the user reads may wrap the refusal; the log keeps the refusal
        refusal = refused_by_writer(error)
        error = refusal or error
        log.update(
            status="Locked" if refusal else "Failed", error_type=type(error).__name__, error=str(error)
        )
    frappe.get_doc(log).insert(ignore_permissions=True)


@contextmanager
def log_failed_execution(sql=None, query_name=None, data_store=False, cache=None):
    """Keep a run that fails in the execution log, then let its error go on.

    The log's table is MyISAM, so the row outlives the rollback of the request
    that failed. A run the concurrency limit turned away never ran, and the
    client retries it, so it is not kept. Nor is a run its reader stopped. One a
    writer's lock refused is kept, though it is answered busy too.
    """
    from insights.exceptions import QueryCancelled
    from insights.insights.doctype.insights_data_source_v3.connectors.duckdb import refused_by_writer

    try:
        yield
    except QueryCancelled:
        raise
    except Exception as e:
        if isinstance(e, ServiceUnavailableError) and not refused_by_writer(e):
            raise
        with suppress(Exception):  # nosemgrep - the run's own error is the one to raise
            create_execution_log(sql, query_name=query_name, data_store=data_store, cache=cache, error=e)
        raise


def detect_encoding(file_path: str):
    file_path: pathlib.Path = pathlib.Path(file_path)
    with open(file_path, "rb") as file:
        result = chardet.detect(file.read())
    return result["encoding"]


def get_owned_file(filename: str):
    """Return the File doc, ensuring the caller uploaded it (or is an admin).

    The upload flow only ever reads back a file the caller just uploaded.
    """
    from insights.insights.doctype.insights_team.insights_team import is_admin

    file = frappe.get_doc("File", filename)
    if file.owner != frappe.session.user and not is_admin(frappe.session.user):
        frappe.throw("You do not have access to this file", frappe.PermissionError)
    return file


def anonymize_data(df, columns_to_anonymize, prefix_by_column=None):
    """
    Anonymizes the data in the specified columns of a DataFrame.

    Args:
        df (pandas.DataFrame): The DataFrame containing the data to be anonymized.
        columns_to_anonymize (list): A list of column names to be anonymized.
        prefix_by_column (dict, optional): A dictionary mapping column names to prefixes.
            If provided, the anonymized values will be prefixed with the corresponding value.
            Defaults to None.

    Returns:
        pandas.DataFrame: The DataFrame with the anonymized data.
    """
    import pandas as pd

    for column in columns_to_anonymize:
        codes = pd.factorize(df[column])[0] + 1
        prefix = prefix_by_column[column] if prefix_by_column else column
        df[column] = prefix + pd.Series(codes).astype(str)

    return df


# A leading control character can pass a formula past an importer that trims
# before it parses, so it counts as a trigger. `@`, `+` and `-` also start
# ordinary data — a handle, a phone number, a text-column negative — so they are
# quoted only when the value has the characters a formula needs to call.
FORMULA_TRIGGERS = ("=", "\t", "\r", "\n")
AMBIGUOUS_STARTS = ("@", "+", "-")
CALL_CHARACTERS = frozenset("|!()")


def quote_formula(value):
    """Prefix a value a spreadsheet would evaluate, so it reads as text."""
    if not isinstance(value, str) or not value:
        return value
    if value.startswith(FORMULA_TRIGGERS) or (
        value.startswith(AMBIGUOUS_STARTS) and CALL_CHARACTERS.intersection(value)
    ):
        return "'" + value
    return value


def as_text(df: "pd.DataFrame") -> "pd.DataFrame":
    """Return the frame with every cell safe to write to a sheet.

    Values only. A header is the alias the query's author chose, and rewriting
    it would rename the columns of every export something downstream parses.
    """
    return df.map(quote_formula)


def xls_to_df(file_path: str) -> "list[pd.DataFrame]":
    import pandas as pd

    file_extension = file_path.split(".")[-1].lower()
    if file_extension != "xlsx" or file_extension != "xls":
        frappe.throw(f"Unsupported file extension: {file_extension}")

    sheets = {}
    excel_file = pd.ExcelFile(file_path)
    for sheet_name in excel_file.sheet_names:
        sheets[sheet_name] = excel_file.parse(sheet_name)
    return sheets


class InsightsPageRenderer(TemplatePage):
    def can_render(self):
        try:
            path = frappe.request.path
        except BaseException:
            path = self.path

        embed_urls = [
            get_app_url("/public"),
            get_app_url("/shared"),
        ]
        if not any(path.startswith(url) for url in embed_urls):
            return False

        return super().can_render()

    def render(self):
        self.set_headers()
        return super().render()

    def set_headers(self):
        allowed_origins = frappe.db.get_single_value("Insights Settings", "allowed_origins")
        if not allowed_origins:
            return

        self.headers = self.headers or {}
        allowed_origins = allowed_origins.split(",") if allowed_origins else []
        allowed_origins = [origin.strip() for origin in allowed_origins]
        allowed_origins = " ".join(allowed_origins)
        self.headers["Content-Security-Policy"] = f"frame-ancestors 'self' {allowed_origins}"


def get_currencies(codes) -> dict:
    """The symbol and number format of each currency code.

    Codes arrive with each result, so nothing is sent ahead. A code with no Currency
    row, or with no symbol, prints as the code, the way fmt_money does.
    `hide_currency_symbol` empties every symbol. A currency's number format is sent
    only under `use_number_format_from_currency`, the flag Desk reads it under.
    """
    codes = {code for code in codes if code}
    if not codes:
        return {}

    hide_symbol = frappe.utils.cint(frappe.defaults.get_global_default("hide_currency_symbol"))
    use_currency_format = frappe.utils.cint(
        frappe.db.get_single_value("System Settings", "use_number_format_from_currency")
    )
    # one read: a measure pointed at the wrong column names as many codes as rows
    rows = frappe.db.get_all(
        "Currency",
        filters={"name": ("in", list(codes))},
        fields=["name", "symbol", "symbol_on_right", "number_format"],
    )
    known = {row.name: row for row in rows}
    empty = frappe._dict()
    return {
        code: {
            "symbol": "" if hide_symbol else known.get(code, empty).symbol or code,
            "symbol_on_right": bool(known.get(code, empty).symbol_on_right),
            "number_format": (use_currency_format and known.get(code, empty).number_format) or "",
        }
        for code in codes
    }
