import frappe

from insights import user_permissions
from insights.decorators import insights_whitelist
from insights.insights.doctype.insights_data_source_v3.ibis_utils import (
    execute_ibis_query,
    get_columns_from_schema,
    to_insights_type,
)
from insights.insights.doctype.insights_table_link_v3.insights_table_link_v3 import (
    InsightsTableLinkv3,
)
from insights.insights.doctype.insights_table_v3.insights_table_v3 import (
    InsightsTablev3,
    get_stored_columns,
)
from insights.insights.doctype.insights_team.insights_team import (
    check_data_source_permission,
    check_table_permission,
)
from insights.not_permitted import answers_refusal
from insights.permission_user import permission_user
from insights.utils import full_names


@insights_whitelist()
def get_all_data_sources():
    data_sources = frappe.get_list(
        "Insights Data Source v3",
        fields=[
            "name",
            "status",
            "title",
            "owner",
            "is_frappe_db",
            "is_site_db",
            "creation",
            "modified",
            "database_type",
        ],
    )
    owner_names = full_names({data_source.owner for data_source in data_sources})
    for data_source in data_sources:
        data_source.owner_name = owner_names.get(data_source.owner) or data_source.owner
    return data_sources


@insights_whitelist()
def get_data_source_tables(data_source: str | None = None, search_term: str | None = None, limit: int = 100):
    tables = frappe.get_list(
        "Insights Table v3",
        filters={
            "data_source": data_source or ["is", "set"],
        },
        or_filters={
            "label": ["is", "set"] if not search_term else ["like", f"%{search_term}%"],
            "table": ["is", "set"] if not search_term else ["like", f"%{search_term}%"],
        },
        fields=["name", "table", "label", "data_source", "last_synced_on"],
        limit=limit,
    )

    ret = []
    for table in tables:
        ret.append(
            frappe._dict(
                {
                    "name": table.name,
                    "label": table.label,
                    "table_name": table.table,
                    "data_source": table.data_source,
                    "last_synced_on": table.last_synced_on,
                }
            )
        )
    return ret


def get_permitted_ibis_table(data_source: str, table_name: str):
    """The table as the current user is allowed to see it.

    Data source exploration reads the source directly, so it stays on a live connection
    instead of pulling the table into the data store. Everything else — team table
    restrictions, doctype row and column permissions — is what the query builder applies,
    and the preview must not show more than a query over the same table would return.

    A table preview belongs to no chart, so it always runs as the caller. It
    sets that here instead of relying on `get_permission_user`, which returns
    the user of any enclosing execution.
    """
    with permission_user(frappe.session.user):
        return InsightsTablev3.get_ibis_table(data_source, table_name, use_live_connection=True)


@insights_whitelist()
@answers_refusal(lambda: {"columns": [], "rows": []})
def get_data_source_table(data_source: str, table_name: str):
    user_permissions.forget()
    q = get_permitted_ibis_table(data_source, table_name).head(100)
    data, _ = execute_ibis_query(q, cache_expiry=24 * 60 * 60)

    return {
        "table_name": table_name,
        "data_source": data_source,
        "columns": get_columns_from_schema(q.schema()),
        "rows": data.to_dict(orient="records"),
        # the table is read as the caller, so what narrowed it is theirs.
        # Returned under the same keys as a card's
        **user_permissions.scope(frappe.session.user),
    }


@insights_whitelist()
def get_data_source_table_row_count(data_source: str, table_name: str):
    """How many rows the table has.

    A refusal raises instead of returning a value. `answers_refusal` exists so
    that a refused card does not read as zero. A count's empty value is zero,
    and a number has no field to hold a refusal, so "0 rows" would tell a
    caller who may not read the table that it is empty.
    """
    table = get_permitted_ibis_table(data_source, table_name)
    result = table.count().execute()
    return int(result)


@insights_whitelist()
@answers_refusal(list)
def get_data_source_table_columns(data_source: str, table_name: str):
    table = get_permitted_ibis_table(data_source, table_name)
    return [
        frappe._dict(
            column=column,
            label=column,
            type=to_insights_type(datatype),
        )
        for column, datatype in table.schema().items()
    ]


@insights_whitelist(methods=["POST"])
def update_data_source_tables(data_source: str):
    check_data_source_permission(data_source)
    ds = frappe.get_doc("Insights Data Source v3", data_source)
    ds.update_table_list()


@insights_whitelist()
def get_table_links(data_source: str, left_table: str, right_table: str):
    check_table_permission(data_source, left_table)
    return InsightsTableLinkv3.get_links(data_source, left_table, right_table)


@insights_whitelist()
def update_table_links(data_source: str):
    check_data_source_permission(data_source)
    ds = frappe.get_doc("Insights Data Source v3", data_source)
    ds.update_table_links(force=True)


def make_data_source(data_source):
    data_source = frappe._dict(data_source)
    ds = frappe.new_doc("Insights Data Source v3")
    ds.database_type = data_source.database_type
    ds.title = data_source.title
    ds.host = data_source.host
    ds.port = data_source.port
    ds.username = data_source.username
    ds.password = data_source.password
    ds.database_name = data_source.database_name
    ds.schema = data_source.schema
    ds.use_ssl = data_source.use_ssl
    ds.ssl_ca = data_source.ssl_ca
    ds.connection_string = data_source.connection_string
    return ds


@insights_whitelist(role="Insights Admin")
def test_connection(data_source: dict):
    ds = make_data_source(data_source)
    return ds.test_connection(raise_exception=True)


@insights_whitelist(role="Insights Admin")
def create_data_source(data_source: dict):
    ds = make_data_source(data_source)
    ds.save()
    return ds.name


@insights_whitelist()
def get_data_sources_of_tables(table_names: list[str]):
    if not table_names:
        return {}
    if not isinstance(table_names, list):
        frappe.throw("Table names should be a list")
    if not all(isinstance(table_name, str) for table_name in table_names):
        frappe.throw("Table names should be a list of strings")

    tables = frappe.get_list(
        "Insights Table v3",
        filters={"name": ["in", table_names]},
        fields=["data_source", "name"],
    )
    data_sources = {}
    for table in tables:
        data_sources[table.data_source] = data_sources.get(table.data_source, [])
        data_sources[table.data_source].append(table.name)

    return data_sources


@insights_whitelist()
def get_schema(data_source: str):
    """Every table of the data source, with its columns, as the caller may see it.

    The sync writes each table's columns down, so a synced table costs nothing to
    describe. A table synced before that is opened on the source, which is one
    connection per table.
    """
    check_data_source_permission(data_source)

    tables = get_data_source_tables(data_source, limit=0)
    stored = get_stored_columns(data_source)
    schema = {}

    for table in tables:
        table_name = table.table_name
        schema[table_name] = {
            "table": table_name,
            "label": table.label,
            "data_source": data_source,
            "columns": [],
        }

        if table.name in stored:
            schema[table_name]["columns"] = [
                frappe._dict(column=column["name"], label=column["name"], type=column["type"])
                for column in stored[table.name].columns
            ]
            continue

        try:
            _table = get_permitted_ibis_table(data_source, table_name)
        except Exception:
            continue
        for column, datatype in _table.schema().items():
            schema[table_name]["columns"].append(
                frappe._dict(
                    column=column,
                    label=column,
                    type=to_insights_type(datatype),
                )
            )

    return schema
