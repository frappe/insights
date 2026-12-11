import frappe


def execute():
    # migrate does not write a new Single field's default, and 0 means no limit
    Singles = frappe.qb.DocType("Singles")
    is_stored = (
        frappe.qb.from_(Singles)
        .select(Singles.field)
        .where((Singles.doctype == "Insights Settings") & (Singles.field == "max_export_rows"))
        .run()
    )
    if not is_stored:
        frappe.db.set_single_value("Insights Settings", "max_export_rows", 100_000)
