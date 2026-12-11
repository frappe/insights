# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe

from insights.insights.doctype.insights_data_source_v3.insights_data_source_v3 import after_request
from insights.insights.doctype.insights_table_v3.insights_table_v3 import store_columns
from insights.utils import InsightsDataSourcev3


def execute():
    """Write down the columns of every table synced before the sync recorded them.

    Without this, column search sees only the tables synced after the upgrade.

    Reading a table's shape needs the source, so this is one connection per table,
    and a source that is firewalled or asleep is a timeout per table. That cost
    does not belong inside `bench migrate`, which has to finish whether or not a
    customer's database answers, so the backfill is a job. Until it runs, column
    search matches fewer tables and nothing else.
    """
    frappe.enqueue(
        "insights.patches.backfill_table_columns.backfill_table_columns",
        queue="long",
        timeout=3600,
        job_id="insights::backfill_table_columns",
        deduplicate=True,
    )


def backfill_table_columns():
    # PostgreSQL cannot compare a json column with '', which frappe's "is not set" filter does
    # before frappe#42794. A JSON column never holds '' on MariaDB either.
    Table = frappe.qb.DocType("Insights Table v3")
    tables = (
        frappe.qb.from_(Table)
        .select(Table.name, Table.data_source, Table["table"])
        .where(Table["columns"].isnull())
        .orderby(Table.data_source)
        .run(as_dict=True)
    )

    for table in tables:
        try:
            data_source = InsightsDataSourcev3.get_doc(table.data_source)
            store_columns(table.data_source, table.table, data_source.get_ibis_table(table.table).schema())
        except Exception:
            print(f"Could not read the columns of {table.table} of {table.data_source}")
            frappe.db.rollback()
        finally:
            frappe.db.commit()

    after_request()
