import math

import frappe
import ibis
import ibis.expr.operations as ops
import ibis.expr.types as ir
import ibis.selectors as s
import pandas as pd
from frappe.utils import now_datetime

from insights.exceptions import QueryRefused
from insights.insights.query_builders.sql_functions import (
    get_fiscal_year_start_date,
    get_week_start_day_index,
    handle_timespan,
)


def _one_per_row(query: ir.Table) -> ir.IntegerColumn:
    # A constant, since the column can be null and SQL Server cannot count a bare `IS NULL`. Read from a
    # column, since ibis refuses query.count() once the query is derived further, and on MySQL makes it
    # a SUM with `where`: null when there are no rows, or the condition is null in every row.
    return query[query.columns[0]].isnull().ifelse(1, 1)


# aggregate functions
def count(
    column: ir.Column = None,
    where: ir.BooleanValue = None,
    group_by=None,
    order_by=None,
):
    """
    def count(column=None, where=None)

    Count the number of non-null values in a column, or the number of rows when no column is given.

    Examples:
    - count()
    - count(user_id)
    - count(user_id, status == 'Active')
    - count(user_id, group_by=month(date), order_by=asc(date))
    """

    if column is None:
        query = frappe.flags.current_ibis_query
        column = _one_per_row(query)

    if group_by is not None:
        return column.count(where=where).over(group_by=group_by, order_by=order_by)

    return column.count(where=where)


def count_if(condition: ir.BooleanValue, column: ir.Column = None, group_by=None, order_by=None):
    """
    def count_if(condition)

    Count the number of rows that satisfy a condition.

    Examples:
    - count_if(status == 'Active')
    - count_if(status == 'Active', user_id)
    - count_if(status == 'Active', user_id, group_by=month(date), order_by=asc(date))
    """

    return count(column, where=condition, group_by=group_by, order_by=order_by)


def min(column: ir.Column, where: ir.BooleanValue = None, group_by=None, order_by=None):
    """
    def min(column, where=None)

    Find the minimum value in a column.

    Examples:
    - min(column)
    - min(column, where=status == 'Active')
    - min(column, group_by=user_id, order_by=date)
    - min(column, group_by=[user_id, month(date)], order_by=asc(date))
    """

    if group_by is not None:
        return column.min(where=where).over(group_by=group_by, order_by=order_by)

    return column.min(where=where)


def max(column: ir.Column, where: ir.BooleanValue = None, group_by=None, order_by=None):
    """
    def max(column, where=None)

    Find the maximum value in a column.

    Examples:
    - max(column)
    - max(column, status == 'Active')
    - max(column, group_by=user_id, order_by=date)
    """

    if group_by is not None:
        return column.max(where=where).over(group_by=group_by, order_by=order_by)

    return column.max(where=where)


def sum(
    column: ir.NumericColumn,
    where: ir.BooleanValue = None,
    group_by=None,
    order_by=None,
):
    """
    def sum(column, where=None)

    Find the sum of values in a column.

    Examples:
    - sum(column)
    - sum(column, status == 'Active')
    - sum(column, group_by=user_id, order_by=date)
    """

    if group_by is not None:
        return column.sum(where=where).over(group_by=group_by, order_by=order_by)

    return column.sum(where=where)


def avg(
    column: ir.NumericColumn,
    where: ir.BooleanValue = None,
    group_by=None,
    order_by=None,
):
    """
    def avg(column, where=None)

    Find the average of values in a column.

    Examples:
    - avg(column)
    - avg(column, status == 'Active')
    - avg(column, group_by=user_id, order_by=date)
    """

    if group_by is not None:
        return column.mean(where=where).over(group_by=group_by, order_by=order_by)

    return column.mean(where=where)


def median(
    column: ir.NumericColumn,
    where: ir.BooleanValue = None,
    group_by=None,
    order_by=None,
):
    """
    def median(column, where=None)

    Find the median value in a column.

    Examples:
    - median(column)
    - median(column, status == 'Active')
    - median(column, group_by=user_id, order_by=date)
    """

    if group_by is not None:
        return column.median(where=where).over(group_by=group_by, order_by=order_by)

    return column.median(where=where)


def group_concat(column: ir.Column, sep: str = ",", where: ir.BooleanValue = None):
    """
    def group_concat(column, sep=',', where=None)

    Concatenate values of a column into a single string.

    Examples:
    - group_concat(column)
    - group_concat(column, '-', status == 'Active')
    """
    return column.group_concat(sep=sep, where=where)


def distinct_count(column: ir.Column, where: ir.BooleanValue = None, group_by=None, order_by=None):
    """
    def distinct_count(column, where=None)

    Count the number of unique values in a column.

    Examples:
    - distinct_count(column)
    - distinct_count(column, status == 'Active')
    - distinct_count(column, group_by=user_id, order_by=date)
    """

    if group_by is not None:
        return column.nunique(where=where).over(group_by=group_by, order_by=order_by)

    return column.nunique(where=where)


def sum_if(condition: ir.BooleanValue, column: ir.NumericColumn):
    """
    def sum_if(condition, column)

    Find the sum of values in a column that satisfy a condition.

    Examples:
    - sum_if(status == 'Active', column)
    """
    return sum(column, where=condition)


def distinct_count_if(condition: ir.BooleanValue, column: ir.Column):
    """
    def distinct_count_if(condition, column)

    Count the number of unique values in a column that satisfy a condition.

    Examples:
    - distinct_count_if(status == 'Active', column)
    """
    return distinct_count(column, where=condition)


def is_in(column: ir.Column, *values: tuple[ir.Value, ...]):
    """
    def is_in(column, *values)

    Check if value is in a list of values.

    Examples:
    - is_in(status, 'Active', 'Inactive')
    - is_in(user_id, 1, 2, 3)
    """
    return column.isin(values)


def is_not_in(column: ir.Column, *values: tuple[ir.Value, ...]):
    """
    def is_not_in(column, *values)

    Check if value is not in a list of values.

    Examples:
    - is_not_in(status, 'Active', 'Inactive')
    - is_not_in(user_id, 1, 2, 3)
    """
    return column.notin(values)


def is_set(column: ir.Column):
    """
    def is_set(column)

    Check if value is not null.

    Examples:
    - is_set(email)
    """
    return column.notnull()


def is_not_set(column: ir.Column):
    """
    def is_not_set(column)

    Check if value is null.

    Examples:
    - is_not_set(email)
    """
    return column.isnull()


def is_between(column: ir.Column, start: ir.Value, end: ir.Value):
    """
    def is_between(column, start, end)

    Check if value is between start and end.

    Examples:
    - is_between(age, 18, 60)
    """
    return column.between(start, end)


def is_not_between(column: ir.Column, start: ir.Value, end: ir.Value):
    """
    def is_not_between(column, start, end)

    Check if value is not between start and end.

    Examples:
    - is_not_between(age, 18, 60)
    """
    return ~column.between(start, end)


# is_within = lambda args, kwargs: None  # TODO


# conditional functions
def if_else(condition: ir.BooleanValue, true_value: ir.Value, false_value: ir.Value):
    """
    def if_else(condition, true_value, false_value)

    Return true_value if condition is true, else return false_value.

    Examples:
    - if_else(status == 'Active', 1, 0)
    """
    return ibis.cases((condition, true_value), else_=false_value)


def one_if(condition: ir.BooleanValue):
    """
    def one_if(condition)

    Convert a boolean condition to 1 or 0.

    Examples:
    - one_if(status == 'Active')
    - one_if(age > 18)
    """
    return if_else(condition, 1, 0)


def case(condition: ir.BooleanValue, value: ir.Value, *args: tuple[ir.BooleanValue, ir.Value]):
    """
    def case(condition, value, *args)

    Return value if condition is true, else return value of the next condition.

    Examples:
    - case(age > 18, 'Eligible', 'Not Eligible')
    - case(age > 30, 'Above 30', age > 20, 'Above 20')
    """
    branches = [(condition, value)]
    for i in range(0, len(args) - 1, 2):
        branches.append((args[i], args[i + 1]))

    if len(args) % 2 == 1:
        return ibis.cases(*branches, else_=args[-1])
    else:
        return ibis.cases(*branches)


def cases(*branches: tuple[ir.BooleanValue, ir.Value], else_=None):
    """
    def cases(*branches, else_=None)

    Create a multi-branch if-else expression using condition-value pairs. Equivalent to a SQL CASE statement.

    Examples:
    - cases((age < 18, 'Minor'), (age < 65, 'Adult'), else_='Senior')
    - cases((status == 'Active', 1), (status == 'Inactive', 0), else_=-1)
    """
    return ibis.cases(*branches, else_=else_)


# number Functions
def abs(column: ir.NumericColumn):
    """
    def abs(column)

    Return the absolute value of a column.

    Examples:
    - abs(column)
    """
    return column.abs()


def round(column: ir.NumericColumn, decimals: int = 0):
    """
    def round(column, decimals=0)

    Round the values of a column to the nearest integer.

    Examples:
    - round(column)
    - round(column, 2)
    """
    return column.round(decimals)


def floor(column: ir.NumericColumn):
    """
    def floor(column)

    Return the floor of a column.

    Examples:
    - floor(column)
    """
    return column.floor()


def ceil(column: ir.NumericColumn):
    """
    def ceil(column)

    Return the ceiling of a column.

    Examples:
    - ceil(column)
    """
    return column.ceil()


# String Functions


def lower(column: ir.StringColumn):
    """
    def lower(column)

    Convert the values of a column to lowercase.

    Examples:
    - lower(column)
    """
    return column.lower()


def upper(column: ir.StringColumn):
    """
    def upper(column)

    Convert the values of a column to uppercase.

    Examples:
    - upper(column)
    """
    return column.upper()


def concat(column: ir.StringColumn, *args: tuple[str | ir.Column, ...]):
    """
    def concat(column, *args)

    Concatenate values of multiple strings or string columns into one string.

    Examples:
    - concat(first_name, ' ', last_name)
    """
    return column.concat(*args)


def replace(column: ir.StringColumn, old: str, new: str):
    """
    def replace(column, old, new)

    Replace a substring with another substring in a column.

    Examples:
    - replace(email, '@', ' at ')
    """
    return column.replace(old, new)


def find(column: ir.StringColumn, sub: str):
    """
    def find(column, sub)

    Find the position of a substring in a column.

    Examples:
    - find(email, '@')
    """
    return column.find(sub)


def substring(column: ir.StringColumn, start: int, length: int | None = None):
    """
    def substring(column, start, length=None)

    Extract a substring from a column.

    Examples:
    - substring(email, 0, 3)
    - substring(email, find(email, '@'))
    """
    return column.substr(start, length)


def contains(column: ir.StringColumn, sub: str):
    """
    def contains(column, sub)

    Check if a substring is present in a column.

    Examples:
    - contains(email, '@')
    - contains(name, first_name)
    """
    return column.contains(sub)


# not_contains = lambda column, *args, **kwargs: ~column.contains(*args, **kwargs)
def not_contains(column: ir.StringColumn, sub: str):
    """
    def not_contains(column, sub)

    Check if a substring is not present in a column.

    Examples:
    - not_contains(email, '@')
    - not_contains(name, first_name)
    """
    return ~column.contains(sub)


def starts_with(column: ir.StringColumn, sub: str):
    """
    def starts_with(column, sub)

    Check if a column starts with a substring.

    Examples:
    - starts_with(email, 'info')
    """
    return column.startswith(sub)


def ends_with(column: ir.StringColumn, sub: str):
    """
    def ends_with(column, sub)

    Check if a column ends with a substring.

    Examples:
    - ends_with(email, '.com')
    """
    return column.endswith(sub)


def length(column: ir.StringColumn):
    """
    def length(column)

    Find the length of a column.

    Examples:
    - length(column)
    """
    return column.length()


# we can auto detect max_split but will need to execute the query
# keeping it explicit for now
def textsplit(column: ir.StringColumn, delimiter: str, max_splits: int):
    """
    def textsplit(column, delimiter, max_splits)

    Split text into multiple columns using a delimiter.

    Examples:
    - textsplit(address, ',', 4)
    - textsplit(email, '@', 2)
    """
    query = frappe.flags.current_ibis_query
    if query is None:
        return column  # return original column if query is not found

    column_name = column.get_name() if hasattr(column, "get_name") else str(column)

    for i in range(max_splits):
        query = query.mutate(**{f"{column_name}_split_{i + 1}": column.split(delimiter)[i]})

    return query


JSON_VALUE_TYPES = {
    "string": "string",
    "text": "string",
    "int": "int64",
    "integer": "int64",
    "float": "float64",
    "decimal": "float64",
    "number": "float64",
    "bool": "boolean",
    "boolean": "boolean",
    "date": "date",
    "datetime": "timestamp",
    "timestamp": "timestamp",
}


def _json_text(column: ir.StringColumn, path: str):
    """Walk a dotted `path` into a JSON string column and return it as text.

    Returns SQL NULL for both a missing key and an explicit JSON ``null`` — casting
    JSON to string otherwise yields the literal text ``'null'``, which silently
    poisons comparisons and type inference. Numeric path segments index arrays.
    """
    if _backend_name(column) == "duckdb":
        return _duckdb_json_text(column, path)

    value = normalize_json(column).cast("json")
    for segment in str(path).split("."):
        if not segment:
            continue
        value = value[int(segment)] if segment.lstrip("-").isdigit() else value[segment]

    raw = value.cast("string")
    # strip the quotes JSON puts around string values
    text = ibis.cases(
        (
            raw.startswith('"') & raw.endswith('"'),
            raw.substr(1, raw.length() - 2),
        ),
        (raw.startswith('"'), raw.substr(1)),
        (raw.endswith('"'), raw.substr(0, raw.length() - 1)),
        else_=raw,
    )
    return (raw == "null").ifelse(ibis.null(), text)


def _backend_name(column: ir.Column) -> str | None:
    try:
        return column.get_backend().name
    except ibis.common.exceptions.IbisError:
        return None  # nosemgrep - expression validation builds on an unbound table, which has no backend


@ibis.udf.scalar.builtin(name="json_valid")
def _json_valid(value: str) -> bool: ...


@ibis.udf.scalar.builtin(name="json_extract_string")
def _json_extract_string(value: str, path: str) -> str: ...


def _duckdb_json_text(column: ir.StringColumn, path: str):
    # normalize only the rows that are not JSON already: the regexes cost more than
    # the parse, and they corrupt a valid document whose values hold a quote
    normalized = normalize_json(column)
    document = ibis.cases(
        (_json_valid(column), column),
        (_json_valid(normalized), normalized),
    )
    return _json_extract_string(document, _duckdb_json_path(path))


def _duckdb_json_path(path: str) -> str:
    json_path = "$"
    for segment in str(path).split("."):
        if not segment:
            continue
        if segment.lstrip("-").isdigit():
            index = int(segment)
            json_path += f"[{index}]" if index >= 0 else f"[#{index}]"
        else:
            key = segment.replace("\\", "\\\\").replace('"', '\\"')
            json_path += f'."{key}"'
    return json_path


def json_value(column: ir.StringColumn, path: str, type: str = "string"):
    """
    def json_value(column, path, type='string')

    Read a single value out of a JSON column as a regular column.

    Unlike json_extract, this returns a value you can use anywhere — inside filters,
    summaries or other expressions — and you say what the type is instead of it being
    guessed. A missing key or a JSON null gives an empty value. Use dots to reach
    nested keys, and numbers to pick out of a list.

    Types: string, int, float, bool, date, timestamp

    Examples:
    - json_value(properties, 'product')
    - json_value(properties, 'address.city')
    - json_value(properties, 'items.0.name')
    - json_value(payload, 'amount', 'float')
    - json_value(payload, 'signed_up_at', 'timestamp')
    """
    text = _json_text(column, path)

    target = JSON_VALUE_TYPES.get(str(type).lower())
    if target is None:
        frappe.throw(
            f"Invalid type '{type}' for json_value. Valid types: {', '.join(sorted(set(JSON_VALUE_TYPES)))}"
        )

    # try_cast so a stray malformed value becomes empty instead of failing the query
    return text if target == "string" else text.try_cast(target)


def json_extract(column: ir.StringColumn, *field_names: str):
    """
    def json_extract(column, *field_names)

    Extract fields from a JSON column into separate columns with auto-detected types.

    Examples:
    - json_extract(column, 'column1', 'column2')
    - json_extract(api_response, 'id', 'name', 'lat', 'lon')
    """
    query = frappe.flags.current_ibis_query
    if query is None:
        return column  # return original column if query is not found

    clean_columns = {field: _json_text(column, field) for field in field_names}

    data = query.select(**clean_columns).limit(50).execute()

    for field in field_names:
        clean_col = clean_columns[field]
        # a null says nothing about the type, and infer_type reads it as a number
        values = data[field].dropna().tolist()

        if values:
            # infer_type_from_list speaks Frappe's type names ("Integer"), which ibis
            # cannot coerce — translate before casting
            inferred_type = infer_type_from_list(values)
            target = JSON_VALUE_TYPES.get(str(inferred_type).lower(), "string")
            if target != "string":
                clean_col = clean_col.try_cast(target)

        query = query.mutate({field: clean_col})

    return query


def normalize_json(column: ir.StringColumn):
    """
    def normalize_json(column)

    Normalize a JSON string by replacing single quotes with double quotes and unescaping escaped single quotes.

    Examples:
    - normalize_json(api_response)
    """
    return (
        column
        # opening quote: a ' that follows {  [  ,  or  :
        .re_replace(r"([{\[,:]\s*)'", r'\1"')
        # closing quote: a ' that precedes }  ]  ,  or  :
        .re_replace(r"'(\s*[}\],:])", r'"\1')
        # unescape Python's \' (apostrophe inside a single-quoted value)
        .re_replace(r"\\'", "'")
    )


# date functions
def year(column: ir.DateValue):
    """
    def year(column)

    Extract the year from a date column.

    Examples:
    - year(order_date)
    """
    return column.year()


def quarter(column: ir.DateValue):
    """
    def quarter(column)

    Extract the quarter from a date column.

    Examples:
    - quarter(order_date)
    """
    return column.quarter()


def month(column: ir.DateValue):
    """
    def month(column)

    Extract the month from a date column.

    Examples:
    - month(order_date)
    """
    return column.month()


def week_of_year(column: ir.DateValue):
    """
    def week_of_year(column)

    Extract the week of the year (1-53) from a date column.

    Examples:
    - week_of_year(order_date)
    """
    return column.week_of_year()


def day_of_year(column: ir.DateValue):
    """
    def day_of_year(column)

    Extract the day of the year (1-366) from a date column.

    Examples:
    - day_of_year(order_date)
    """
    return column.day_of_year()


def day_of_week(column: ir.DateValue):
    """
    def day_of_week(column)

    Extract the day of the week (0-6) from a date column.

    Examples:
    - day_of_week(order_date)
    """
    return column.day_of_week.index()


def day_name(column: ir.DateValue):
    """
    def day_name(column)

    Extract the name of the day (Monday-Sunday) from a date column.

    Examples:
    - day_name(order_date)
    """
    return column.day_of_week.full_name()


def day(column: ir.DateValue):
    """
    def day(column)

    Extract the day from a date column.

    Examples:
    - day(order_date)
    """
    return column.day()


def hour(column: ir.TimeValue):
    """
    def hour(column)

    Extract the hour from a time column.

    Examples:
    - hour(time_column)
    """
    return column.hour()


def minute(column: ir.TimeValue):
    """
    def minute(column)

    Extract the minute from a time column.

    Examples:
    - minute(time_column)
    """
    return column.minute()


def second(column: ir.TimeValue):
    """
    def second(column)

    Extract the second from a time column.

    Examples:
    - second(time_column)
    """
    return column.second()


def microsecond(column: ir.TimeValue):
    """
    def microsecond(column)

    Extract the microsecond from a time column.

    Examples:
    - microsecond(time_column)
    """
    return column.microsecond()


def format_date(column: ir.DateValue, format_str: str):
    """
    def format_date(column, format_str)

    Format a date column according to a format string.

    Examples:
    - format_date(order_date, '%Y-%m-%d')
    """
    return column.strftime(format_str)


_SECONDS_PER_UNIT = {"hour": 3600, "minute": 60, "second": 1}


def date_diff(column: ir.DateValue, other: ir.DateValue, unit: str = "day"):
    """
    def date_diff(column, other, unit)

    Calculate `column` minus `other`. The unit can be year, quarter, month, week, day, hour, minute, or second. Hour, minute and second count the whole units elapsed between the two datetimes. Day counts the days between the two dates. Larger units compare the dates, and each database counts them its own way: DuckDB, which the data store runs on, counts the month, quarter and year boundaries crossed and the whole weeks elapsed. MariaDB and MySQL count the whole units elapsed. Postgres counts the whole months and years elapsed, and rounds weeks and quarters to the nearest whole unit. SQLite has only day and smaller units.

    Examples:
    - date_diff(delivery_date, order_date, 'day')
    - date_diff(delivery_date, order_date, 'week')
    - date_diff(resolved_on, opened_on, 'hour')
    """

    if unit in _SECONDS_PER_UNIT:
        if not column.type().is_timestamp():
            column = column.cast("timestamp")
        if not other.type().is_timestamp():
            other = other.cast("timestamp")
        # not by epoch: SQLite's drops each side's fraction, and MariaDB's is null
        # before 1970. SQLite keeps no part finer than a millisecond
        seconds = _whole_seconds_between(column, other) + (column.millisecond() - other.millisecond()) / 1000
        return (seconds.abs() // _SECONDS_PER_UNIT[unit] * seconds.sign()).cast("int64")

    if not column.type().is_date():
        column = column.cast("date")
    if not other.type().is_date():
        other = other.cast("date")

    return column.delta(other, unit=unit)


def _whole_seconds_between(column: ir.TimestampValue, other: ir.TimestampValue):
    def second_of_day(value):
        return value.hour() * 3600 + value.minute() * 60 + value.second()

    return date_diff(column, other, "day") * 86400 + second_of_day(column) - second_of_day(other)


def time_diff(
    column: ir.TimeValue,
    other: ir.TimeValue,
    unit: str = "second",
):
    """
    def time_diff(column, other, unit)

    Calculate the difference between the times of day of two columns, ignoring their dates. The unit can be hour, minute, second, millisecond, microsecond, nanosecond. Use date_diff for the time between two datetimes.

    Examples:
    - time_diff(start_time, end_time, 'hour')
    - time_diff(start_time, end_time, 'minute')
    """

    if not column.type().is_time():
        column = column.cast("time")
    if not other.type().is_time():
        other = other.cast("time")

    return column.delta(other, unit=unit)


def date_add(column: ir.DateValue, value: int, unit: str):
    """
    def date_add(column, value, unit)

    Add a value to a date column. The unit can be seconds, minutes, hours, days, weeks, months, or years.

    Examples:
    - date_add(order_date, 1, 'days')
    - date_add(order_date, 1, 'weeks')
    """
    return column + ibis.interval(value, unit)


def date_sub(column: ir.DateValue, value: int, unit: str):
    """
    def date_sub(column, value, unit)

    Subtract a value from a date column. The unit can be seconds, minutes, hours, days, weeks, months, or years.

    Examples:
    - date_sub(order_date, 1, 'days')
    - date_sub(order_date, 1, 'weeks')
    """
    return column - ibis.interval(value, unit)


def within(column: ir.DateValue, timespan: str):
    """
    def within(column, timespan)

    Filter rows within a timespan. The timespan can be 'Last [N] [Parts]', 'Current [Parts]', or 'Next [N] [Parts]'.
    Parts can be 'day', 'week', 'month', 'quarter', 'year', 'fiscal year' or 'fiscal quarter'.

    Examples:
    - within(order_date, 'Last 7 days')
    - within(order_date, 'Current month')
    - within(order_date, 'Next 2 weeks')
    """
    return handle_timespan(column, timespan)


def now():
    """
    def now()

    Get the current timestamp based on site's system timezone

    Examples:
    - now()
    """
    return ibis.literal(now_datetime())


def today():
    """
    def today()

    Get the current date.

    Examples:
    - today()
    """
    return ibis.today()


# utility functions
def to_inr(curr: ir.StringValue, amount: ir.NumericValue, rate: int = 83):
    """
    def to_inr(curr, amount, rate=83)

    Convert an amount from USD to INR.

    Examples:
    - to_inr('USD', amount)
    - to_inr('USD', amount, 75)
    - to_inr('USD', amount, exchange_rate)
    """
    return if_else(curr == "USD", amount * rate, amount)


def to_usd(curr: ir.StringValue, amount: ir.NumericValue, rate: int = 83):
    """
    def to_usd(curr, amount, rate=83)

    Convert an amount from INR to USD.

    Examples:
    - to_usd('INR', amount)
    - to_usd('INR', amount, 75)
    - to_usd('INR', amount, exchange_rate)
    """
    return if_else(curr == "INR", amount / rate, amount)


def literal(value):
    """
    def literal(value)

    Create a literal value.

    Examples:
    - literal(1)
    - literal('Active')
    """
    return ibis.literal(value)


def constant(value):
    """
    def constant(value)

    Create a constant value.

    Examples:
    - constant(1)
    - constant('Active')
    """
    return ibis.literal(value)


def row_number():
    """
    def row_number()

    Assign a unique number to each row.
    """
    return ibis.row_number()


def coalesce(*args):
    """
    def coalesce(*args)

    Return the first non-null value in a list of columns.

    Examples:
    - coalesce(column1, column2, column3)
    """
    return ibis.coalesce(*args)


def if_null(column, value):
    """
    def if_null(column, value)

    Replace null values in a column with a default value.

    Examples:
    - if_null(email, 'No Email')
    """
    return ibis.coalesce(column, value)


def null_if(column, value):
    """
    def null_if(column, value)

    Treat a placeholder value as empty.

    Useful when a source writes something like an empty string or 'undefined'
    instead of leaving the value blank, which would otherwise be counted as a
    real value.

    Examples:
    - null_if(team, '')
    - null_if(city, 'undefined')
    """
    return (column == value).ifelse(ibis.null(), column)


def asc(column):
    """
    def asc(column)

    Sort a column in ascending order.

    Examples:
    - asc(column)
    """
    return ibis.asc(column)


def desc(column):
    """
    def desc(column)

    Sort a column in descending order.

    Examples:
    - desc(column)
    """
    return ibis.desc(column)


def previous_value(column: ir.Column, group_by=None, order_by=None, offset=1):
    """
    def previous_value(column, group_by=None, order_by=None, offset=1)

    Get the value of a column in the previous row. Provide group_by and order_by columns for partitioning and ordering.

    Examples:
    - previous_value(amount)
    - previous_value(amount, group_by=user_id, order_by=date)
    - previous_value(amount, group_by=[user_id, month(date)], order_by=asc(date))
    """
    return column.lag(offset).over(group_by=group_by, order_by=order_by)


def next_value(column: ir.Column, group_by=None, order_by=None, offset=1):
    """
    def next_value(column, group_by=None, order_by=None, offset=1)

    Get the value of a column in the next row. Provide group_by and order_by columns for partitioning and ordering.

    Examples:
    - next_value(amount)
    - next_value(amount, group_by=user_id, order_by=date)
    - next_value(amount, group_by=[user_id, month(date)], order_by=asc(date))
    """
    return column.lead(offset).over(group_by=group_by, order_by=order_by)


_DATE_GRAINS = ("day", "week", "month", "quarter", "year", "fiscal_year", "fiscal_quarter")
_DATETIME_GRAINS = ("second", "minute", "hour", *_DATE_GRAINS)


def _grains(dtype):
    return _DATETIME_GRAINS if dtype.is_timestamp() else _DATE_GRAINS


def _apply_granularity(column, granularity, data_type=None):
    """`column` moved to the start of its `granularity` period, keeping its name.
    The underscore keeps it out of the expression functions."""
    if granularity not in _DATETIME_GRAINS:
        supported = ", ".join(_DATETIME_GRAINS)
        frappe.throw(
            frappe._("Granularity {0} is not supported for {1} columns. Supported granularities: {2}").format(
                granularity, data_type, supported
            ),
            QueryRefused,
            title=frappe._("Unsupported Granularity"),
        )

    if granularity == "week":
        return week_start(column).name(column.get_name())
    if granularity == "fiscal_year":
        return fiscal_year_start(column).name(column.get_name())
    if granularity == "fiscal_quarter":
        return _fiscal_period_start(column, 3).name(column.get_name())

    truncate_unit = {
        "second": "s",
        "minute": "m",
        "hour": "h",
        "day": "D",
        "quarter": "Q",
        "month": "M",
        "year": "Y",
    }
    return column.truncate(truncate_unit[granularity]).name(column.get_name())


def _period_grain(date_column: ir.Value):
    """The grain a summarize or a granularity function grouped `date_column` at,
    read from the expressions that made the column, or None when nothing did."""
    node = date_column.op()
    while True:
        if isinstance(node, ops.Alias | ops.Cast):
            node = node.arg
            continue
        if not isinstance(node, ops.Field):
            break
        rel = node.rel
        while not isinstance(rel, ops.Project | ops.Aggregate | ops.JoinChain) and hasattr(rel, "parent"):
            rel = rel.parent
        if not isinstance(rel, ops.Project | ops.Aggregate | ops.JoinChain) or node.name not in rel.values:
            break
        node = rel.values[node.name]

    for value in node.find((ops.Field, ops.Cast)):
        if not value.dtype.is_temporal():
            continue
        for grain in _grains(value.dtype):
            if _apply_granularity(value.to_expr(), grain, value.dtype).op().arg == node:
                return grain


def _period_key(date_column, grain):
    """A number for each period, and the step between two periods' numbers.
    It uses no backend's date difference above a day: SQLite has none, and Postgres
    rounds a quarter's."""
    if grain == "week":
        # not by week_start: SQLite before 3.46 cannot subtract a computed number of days.
        # 1970-01-01 is a Thursday, day 3 of a week that starts on Monday
        days = date_diff(date_column, ibis.date(1970, 1, 1), "day")
        return days - ((days + 3 - get_week_start_day_index()) % 7 + 7) % 7, 7
    period_start = _apply_granularity(date_column, grain, date_column.type())
    if grain in _SECONDS_PER_UNIT:
        return _whole_seconds_between(period_start, ibis.timestamp("1970-01-01 00:00:00")), _SECONDS_PER_UNIT[
            grain
        ]
    if grain in ("year", "fiscal_year"):
        return period_start.year(), 1
    if grain in ("month", "quarter", "fiscal_quarter"):
        return period_start.year() * 12 + period_start.month(), 1 if grain == "month" else 3
    return date_diff(period_start, ibis.date(1970, 1, 1), "day"), 1


def _period_window(column: ir.Column, date_column, offset, grain):
    """The value of `column` in the period `offset` grains away from each row's:
    before it for a positive offset, after it for a negative one."""
    if isinstance(date_column, str):
        date_column = frappe.flags.current_ibis_query[date_column]
    date_column_name = date_column.get_name()
    grain = grain or _period_grain(date_column)
    if not grain:
        raise ValueError(
            f"cannot tell the period of {date_column_name}. Summarize it by a granularity, or pass the grain, such as 'month'"
        )
    if grain not in _grains(date_column.type()):
        raise ValueError(
            f"{date_column_name} has no {grain} period. Pass one of: {', '.join(_grains(date_column.type()))}"
        )
    period, step = _period_key(date_column, grain)
    window = column.max().over(
        group_by=(~s.numeric() & ~s.cols(date_column_name)),
        # MariaDB takes a RANGE frame only over a single sort key, and a nulls-last
        # order compiles to a second one
        order_by=ibis.asc(period, nulls_first=True),
        range=(-offset * step, -offset * step),
    )
    # a null key's RANGE frame is its null peers, whatever the offset
    return ibis.cases((period.notnull(), window))


def previous_period_value(column: ir.Column, date_column: ir.DateColumn, offset=1, grain=None):
    """
    def previous_period_value(column, date_column, offset=1, grain=None)

    Get the value of a column in the period `offset` periods before the row's own, or null when that period has no row or the row has no date. The period is the granularity `date_column` was summarized by, such as month or year. Pass `grain`, such as 'day' or 'month', for a date nothing summarized, such as a table's own date column or one read after a union or a join. Rows are compared within groups of the same values in every column that is neither numeric nor `date_column`, so expect one row per period in each group.

    Examples:
    - previous_period_value(amount, date)
    - previous_period_value(amount, date, 2)
    - previous_period_value(amount, date, 1, 'month')
    """
    return _period_window(column, date_column, offset, grain)


def next_period_value(column: ir.Column, date_column: ir.DateColumn, offset=1, grain=None):
    """
    def next_period_value(column, date_column, offset=1, grain=None)

    Get the value of a column in the period `offset` periods after the row's own, or null when that period has no row or the row has no date. The period is the granularity `date_column` was summarized by, such as month or year. Pass `grain`, such as 'day' or 'month', for a date nothing summarized, such as a table's own date column or one read after a union or a join. Rows are compared within groups of the same values in every column that is neither numeric nor `date_column`, so expect one row per period in each group.

    Examples:
    - next_period_value(amount, date)
    - next_period_value(amount, date, 2)
    - next_period_value(amount, date, 1, 'month')
    """
    return _period_window(column, date_column, -offset, grain)


def percentage_change(column: ir.Column, date_column: ir.DateColumn, offset=1, grain=None):
    """
    def percentage_change(column, date_column, offset=1, grain=None)

    Calculate the percentage change of a column from its value in the period `offset` periods before, as previous_period_value reads it. Null when that value is null or zero.

    Examples:
    - percentage_change(amount, date)
    - percentage_change(amount, date, 2)
    - percentage_change(amount, date, 1, 'month')
    """
    prev_value = previous_period_value(column, date_column, offset, grain)
    return ibis.cases((prev_value != 0, ((column - prev_value) * 100) / abs(prev_value)))


def _row_order(order_by, sort_order, reverse=False):
    keys = order_by if isinstance(order_by, list | tuple) else [order_by]
    row_order = []
    for key in keys:
        if key is None:
            continue
        if isinstance(key, ir.Value) and isinstance(key.op(), ibis.expr.operations.SortKey):
            sort_key = key.op()
        else:
            sort_key = ibis.asc(key).op() if sort_order == "asc" else ibis.desc(key).op()
        if reverse:
            sort_key = sort_key.copy(ascending=not sort_key.ascending)
        row_order.append(sort_key.to_expr())
    if not row_order:
        raise ValueError("pass order_by, such as order_by=date, to say which row is first")
    return row_order


def is_first_row(group_by=None, order_by=None, sort_order="asc"):
    """
    def is_first_row(group_by=None, order_by=None, sort_order="asc")

    Return 1 for the first row in each group and 0 for the other rows. order_by sets the row order and is required, and group_by the groups. sort_order sets the direction of an order_by column. A column wrapped in asc() or desc() keeps its own direction.

    Examples:
    - is_first_row(group_by=user_id, order_by=date)
    - is_first_row(group_by=user_id, order_by=desc(date))
    - is_first_row(group_by=[user_id, month(date)], order_by=[priority, desc(date)])
    """
    index = row_number().over(group_by=group_by, order_by=_row_order(order_by, sort_order))
    return if_else(index == 0, 1, 0)


def is_last_row(group_by=None, order_by=None, sort_order="asc"):
    """
    def is_last_row(group_by=None, order_by=None, sort_order="asc")

    Return 1 for the last row in each group and 0 for the other rows. order_by sets the row order and is required, and group_by the groups. sort_order sets the direction of an order_by column. A column wrapped in asc() or desc() keeps its own direction.

    Examples:
    - is_last_row(group_by=user_id, order_by=date)
    - is_last_row(group_by=user_id, order_by=desc(date))
    - is_last_row(group_by=[user_id, month(date)], order_by=[priority, desc(date)])
    """
    index = row_number().over(group_by=group_by, order_by=_row_order(order_by, sort_order, reverse=True))
    return if_else(index == 0, 1, 0)


def filter_first_row(group_by=None, order_by=None, sort_order="asc"):
    """
    def filter_first_row(group_by=None, order_by=None, sort_order="asc")

    Filter to keep only the first row of each group. order_by sets the row order and is required, and group_by the groups. sort_order sets the direction of an order_by column. A column wrapped in asc() or desc() keeps its own direction.

    Examples:
    - filter_first_row(group_by=user_id, order_by=date)
    - filter_first_row(group_by=user_id, order_by=desc(date))
    - filter_first_row(group_by=[user_id, month(date)], order_by=[priority, desc(date)])
    """
    index = row_number().over(group_by=group_by, order_by=_row_order(order_by, sort_order))
    return index == 0


def create_buckets(column: ir.Column, num_buckets: int):
    """
    def create_buckets(column, num_buckets)

    Create buckets based on the values in a column. The number of buckets will be equal to num_buckets.

    Examples:
    - create_buckets(age, 3)
      -> 0-33, 34-66, 67-100
    """
    query = frappe.flags.current_ibis_query
    if query is None:
        frappe.throw("Failed to create buckets. Query not found")

    values_df = query.select(column).distinct().execute()
    values = [v[0] for v in values_df.values.tolist()]
    values = sorted(values)

    if not values:
        frappe.throw("Failed to create buckets. No data found in the column")

    if len(values) < num_buckets:
        num_buckets = len(values)

    bucket_size = math.ceil(len(values) / num_buckets)
    buckets = []
    for i in range(0, len(values), bucket_size):
        buckets.append(values[i : i + bucket_size])

    branches = []
    for bucket in buckets:
        min_val = bucket[0]
        max_val = bucket[-1]
        label = f"{min_val}-{max_val}"
        branches.append((is_in(column, *bucket), label))

    return ibis.cases(*branches, else_=None)


def week_start(column: ir.DateValue):
    """
    def week_start(column)

    Get the start date of the week for a given date.

    Examples:
    - week_start(order_date)
    """

    week_starts_on = get_week_start_day_index()
    date = column.truncate("D")
    day_of_week = date.day_of_week.index().cast("int32")
    adjusted_week_start = (day_of_week - week_starts_on + 7) % 7
    week_start = date - adjusted_week_start.as_interval("D")
    return week_start


def month_start(column: ir.DateValue):
    """
    def month_start(column)

    Get the start date of the month for a given date.

    Examples:
    - month_start(order_date)
    """
    return column.truncate("M")


def quarter_start(column: ir.DateValue):
    """
    def quarter_start(column)

    Get the start date of the quarter for a given date.

    Examples:
    - quarter_start(order_date)
    """
    return column.truncate("Q")


def year_start(column: ir.DateValue):
    """
    def year_start(column)

    Get the start date of the year for a given date.

    Examples:
    - year_start(order_date)
    """
    return column.truncate("Y")


def fiscal_year_start(column: ir.DateValue):
    """
    def fiscal_year_start(column)

    Get the start date of the fiscal year for a given date.

    Examples:
    - fiscal_year_start(order_date)
    """

    return _fiscal_period_start(column, 12)


def _fiscal_period_start(column: ir.DateValue, months: int):
    """The first day of the fiscal year (12 months) or quarter (3) of each date,
    by the rule of `get_fiscal_period`. Built with `ibis.date` rather than a
    month interval, which SQLite cannot subtract."""
    fy_start = get_fiscal_year_start_date()
    year, month = column.year(), column.month()
    before_start = column.day() < _fiscal_day(year, month, fy_start.day)
    months_in = year * 12 + month - fy_start.month - ibis.ifelse(before_start, 1, 0)
    index = fy_start.month - 1 + months_in - months_in % months
    start_year, start_month = index // 12, index % 12 + 1
    return ibis.date(start_year, start_month, _fiscal_day(start_year, start_month, fy_start.day)).cast("date")


def _fiscal_day(year, month, day: int):
    # every month has the first 28 days
    if day <= 28:
        return day
    leap = ((year % 4 == 0) & (year % 100 != 0)) | (year % 400 == 0)
    days = ibis.cases((month == 2, ibis.ifelse(leap, 29, 28)), (month.isin([4, 6, 9, 11]), 30), else_=31)
    return ibis.least(day, days)


def get_retention_data(date_column: ir.DateValue, id_column: ir.Column, unit: str):
    """
    def get_retention_data(date_column, id_column, unit)

    Calculate retention data based on the cohort analysis. The unit can be day, week, month, or year.

    Examples:
    - get_retention_data(date, user_id, 'day')
    """

    query = frappe.flags.current_ibis_query
    if query is None:
        frappe.throw("Query not found")

    if isinstance(date_column, str):
        date_column = query[date_column]

    if isinstance(id_column, str):
        id_column = query[id_column]

    if date_column.type().is_timestamp():
        date_column = date_column.cast("date")

    if not date_column.type().is_date():
        frappe.throw(f"Invalid date column. Expected date, got {date_column.type()}")

    unit_start = {
        "day": lambda column: column.strftime("%Y-%m-%d").cast("date"),
        "week": week_start,
        "month": lambda column: column.strftime("%Y-%m-01").cast("date"),
        "quarter": quarter_start,
        "year": lambda column: column.strftime("%Y-01-01").cast("date"),
    }[unit]

    query = query.mutate(cohort_start=unit_start(date_column).min().over(group_by=id_column))

    query = query.mutate(cohort_size=id_column.nunique().over(group_by=query.cohort_start))

    query = query.mutate(offset=date_column.delta(query.cohort_start, unit=unit))

    zero_padded_offset = (query.offset < 10).ifelse(
        literal("0").concat(query.offset.cast("string")), query.offset.cast("string")
    )
    query = query.mutate(offset_label=ibis.literal(f"{unit}_").concat(zero_padded_offset))

    query = query.group_by(["cohort_start", "cohort_size", "offset_label"]).aggregate(
        unique_ids=id_column.nunique()
    )

    query = query.mutate(retention=(query.unique_ids / query.cohort_size) * 100)

    return query


def pad_number(number: ir.NumericValue, digits: int):
    """
    def pad_number(number, digits)

    Convert an integer into an n digit string.

    Examples:
    - pad_number(1, 2) -> '01'
    - pad_number(1, 3) -> '001'
    """
    string_number = number.cast("string")
    zero_literal = ibis.literal("0")

    return if_else(
        string_number.length() < digits,
        zero_literal.repeat(digits - string_number.length()).concat(string_number),
        string_number,
    )


def infer_type(value):
    try:
        # test if decimal
        val = pd.to_numeric(value)
        if val % 1 == 0:
            return "Integer"
        return "Decimal"
    except Exception:
        try:
            # test if datetime
            pd.to_datetime(value)
            return "Datetime"
        except Exception:
            return "String"


def infer_type_from_list(values):
    inferred_types = [infer_type(v) for v in values]
    if "String" in inferred_types:
        return "String"
    elif "Datetime" in inferred_types:
        return "Datetime"
    elif "Decimal" in inferred_types:
        return "Decimal"
    elif "Integer" in inferred_types:
        return "Integer"
    else:
        return "String"
