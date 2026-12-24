import frappe

from insights.decorators import insights_whitelist
from insights.utils import full_names


@insights_whitelist()
def get_alerts(query: str):
    alerts = frappe.get_list(
        "Insights Alert",
        filters={"query": query},
        fields=["*"],
    )
    owner_names = full_names({alert.owner for alert in alerts})
    for alert in alerts:
        alert.owner_name = owner_names.get(alert.owner) or alert.owner
    return alerts
