# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import functools
import operator
from collections import Counter

import frappe
from frappe.core.doctype.role.role import get_users as get_users_with_role
from frappe.model.document import Document
from frappe.utils.caching import site_cache

from insights import user_permissions
from insights.not_permitted import refuse
from insights.telemetry import capture_share_granted

# the resource types a team grant may name, and the `object` each reports as
SHARED_OBJECT = {
    "Insights Data Source v3": "data_source",
    "Insights Table v3": "table",
    "Insights Dashboard v3": "dashboard",
    "Insights Chart v3": "chart",
}


class InsightsTeam(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.types import DF

        from insights.insights.doctype.insights_resource_permission.insights_resource_permission import (
            InsightsResourcePermission,
        )
        from insights.insights.doctype.insights_team_member.insights_team_member import (
            InsightsTeamMember,
        )

        team_members: DF.Table[InsightsTeamMember]
        team_name: DF.Data
        team_permissions: DF.Table[InsightsResourcePermission]
    # end: auto-generated types

    def validate(self):
        if frappe.flags.in_migrate or frappe.flags.in_install:
            return

        if self.team_name == "Admin":
            if not self.team_members:
                frappe.throw("Admin team must have at least one member")
            if self.has_value_changed("team_name"):
                frappe.throw("Admin team name cannot be changed")

        for d in self.team_permissions:
            if d.resource_type not in SHARED_OBJECT:
                frappe.throw(f"Invalid resource type: {d.resource_type}")
        self.validate_table_restrictions()

    def validate_table_restrictions(self):
        """Refuse a new or changed Table Restriction that is not a condition on
        its table's columns. Otherwise every query on the table fails later with
        a raw error."""
        before = self.get_doc_before_save()
        held = {(d.resource_name, d.table_restrictions) for d in before.team_permissions} if before else set()
        for d in self.team_permissions:
            if (
                d.resource_type == "Insights Table v3"
                and (d.table_restrictions or "").strip()
                and (d.resource_name, d.table_restrictions) not in held
            ):
                check_table_restriction(d.resource_name, d.table_restrictions)

    def on_trash(self):
        self.prevent_admin_team_deletion()
        clear_cache()

    def on_change(self):
        clear_cache()
        if self.team_name == "Admin" and self.has_value_changed("team_members"):
            self.set_admin_roles()
        self.capture_new_grants()

    def capture_new_grants(self):
        before = self.get_doc_before_save()
        held_before = set()
        if before:
            held_before = {(d.resource_type, d.resource_name) for d in before.team_permissions}

        granted = Counter(
            d.resource_type
            for d in self.team_permissions
            if (d.resource_type, d.resource_name) not in held_before
        )
        for resource_type, count in granted.items():
            capture_share_granted(SHARED_OBJECT[resource_type], "team", count)

    def prevent_admin_team_deletion(self):
        if self.team_name == "Admin":
            frappe.throw("Admin team cannot be deleted")

    def set_admin_roles(self):
        current_admins = get_users_with_role("Insights Admin")
        valid_admins = [m.user for m in self.team_members]

        invalid_admins = list(set(current_admins) - set(valid_admins))
        remove_admin_role(invalid_admins)

        current_admins = list(set(current_admins) - set(invalid_admins))
        new_admins = list(set(valid_admins) - set(current_admins))
        give_admin_role(new_admins)

    def get_members(self):
        return frappe.get_all(
            "User",
            filters={"name": ["in", [m.user for m in self.team_members]]},
            fields=["full_name", "email", "user_image", "name"],
        )

    def get_sources(self):
        return [
            d.resource_name for d in self.team_permissions if d.resource_type == "Insights Data Source v3"
        ]

    def get_tables(self):
        return [d.resource_name for d in self.team_permissions if d.resource_type == "Insights Table v3"]

    def get_allowed_resources(self, resource_type):
        if not self.team_permissions:
            return []
        if resource_type == "Insights Data Source v3":
            return self.get_allowed_sources()
        elif resource_type == "Insights Table v3":
            return self.get_allowed_tables()
        else:
            return []

    def get_allowed_sources(self):
        allowed_sources = self.get_sources()
        sources_of_allowed_tables = frappe.get_all(
            "Insights Table v3",
            filters={"name": ["in", self.get_tables()]},
            pluck="data_source",
            distinct=True,
        )
        return list(set(allowed_sources + sources_of_allowed_tables))

    def get_allowed_tables(self):
        allowed_sources = self.get_sources()
        allowed_tables = self.get_tables()

        sources_of_allowed_tables = frappe.get_all(
            "Insights Table v3",
            filters={"name": ["in", allowed_tables]},
            pluck="data_source",
            distinct=True,
        )

        unrestricted_sources = list(set(allowed_sources) - set(sources_of_allowed_tables))
        allowed_tables_of_unrestricted_sources = frappe.get_all(
            "Insights Table v3",
            filters={"data_source": ["in", unrestricted_sources]},
            pluck="name",
        )

        return list(set(allowed_tables + allowed_tables_of_unrestricted_sources))


def update_admin_team(user, method=None):
    try:
        # a delete runs on_change after on_trash, with every role "changed"
        if user.flags.in_delete or not user.has_value_changed("roles"):
            return

        roles = user.get("roles", [])
        is_user = next((True for role in roles if role.role == "Insights User"), False)
        is_admin = next((True for role in roles if role.role == "Insights Admin"), False)
        if not is_user and not is_admin:
            return

        admin_members = admin_team_members()
        if not is_admin and user.name in admin_members:
            clear_cache()
            frappe.db.delete(
                "Insights Team Member",
                {
                    "parent": "Admin",
                    "user": user.name,
                },
            )
        if is_admin and user.name not in admin_team_members():
            # the cache misses rows written directly, like the delete above
            team = frappe.get_doc("Insights Team", "Admin")
            team.append("team_members", {"user": user.name})
            team.save(ignore_permissions=True)

    except Exception:
        frappe.log_error(title="update_admin_team")


def remove_deleted_user(user, method=None):
    """A row naming a deleted user fails every later save of its team, and
    `update_admin_team` logs that and moves on."""
    frappe.db.delete("Insights Team Member", {"user": user.name})
    clear_cache()


def clear_cache():
    get_teams.clear_cache()
    admin_team_members.clear_cache()
    _get_allowed_resources_for_user.clear_cache()


@site_cache(ttl=60 * 60 * 24)
def get_teams(user):
    Team = frappe.qb.DocType("Insights Team")
    TeamMember = frappe.qb.DocType("Insights Team Member")
    return (
        frappe.qb.from_(Team)
        .select(Team.name)
        .distinct()
        .join(TeamMember)
        .on(Team.name == TeamMember.parent)
        .where(TeamMember.user == user)
        .run(pluck=True)
    ) or []


@site_cache(ttl=60 * 60 * 24)
def admin_team_members():
    return frappe.get_all(
        "Insights Team Member",
        filters={"parent": "Admin"},
        pluck="user",
    )


def is_admin(user):
    return (
        user == "Administrator" or user in admin_team_members() or "System Manager" in frappe.get_roles(user)
    )


def get_allowed_resources_for_user(resource_type, user=None):
    user = user or frappe.session.user
    return _get_allowed_resources_for_user(resource_type, user)


@site_cache(ttl=60 * 60 * 24)
def _get_allowed_resources_for_user(resource_type, user):
    permsisions_disabled = not frappe.db.get_single_value("Insights Settings", "enable_permissions")
    if permsisions_disabled or is_admin(user):
        return frappe.get_all(resource_type, pluck="name")

    teams = get_teams(user)
    if not teams:
        return []

    resources = []
    for team in teams:
        team = frappe.get_cached_doc("Insights Team", team)
        resources.extend(team.get_allowed_resources(resource_type))

    return list(set(resources))


# not used anymore in v3
# the permissions are enforced from permissions.py:get_*_query_conditions
def get_permission_filter(resource_type, user=None):
    if not frappe.db.get_single_value("Insights Settings", "enable_permissions"):
        return {}

    user = user or frappe.session.user
    if is_admin(user):
        return {}

    allowed_resource = get_allowed_resources_for_user(resource_type, user)
    if not allowed_resource:
        return {"name": ["is", "not set"]}
    return {"name": ["in", allowed_resource]}


def check_data_source_permission(source_name, user=None, raise_error=True):
    if not frappe.db.get_single_value("Insights Settings", "enable_permissions"):
        return True

    user = user or frappe.session.user
    if is_admin(user):
        return True

    allowed_sources = get_allowed_resources_for_user("Insights Data Source v3", user)

    if source_name not in allowed_sources:
        if raise_error:
            refuse(message=frappe._("You do not have permission to access this data source"))
        else:
            return False

    return True


def check_table_permission(data_source, table, user=None, raise_error=True):
    """Whether this user may read this table.

    On the site database, only desk's own permissions let a reader in. A team
    grant and being an admin count for nothing there. On other data sources
    only a team grant lets a reader in, and an admin always passes.

    A refusal raises `NotPermitted`, which `answers_refusal` catches, as every
    other check here does: this reader may not read this data.
    """
    from insights.insights.doctype.insights_table_v3.insights_table_v3 import (
        desk_reads_table,
        get_table_name,
        is_site_db,
    )
    from insights.permissions import check_app_permission

    user = user or frappe.session.user
    if is_site_db(data_source):
        permitted = desk_reads_table(table, user)
    elif is_admin(user):
        permitted = True
    elif not frappe.db.get_single_value("Insights Settings", "enable_permissions"):
        # every Insights user, but not a guest or a user without an Insights role
        permitted = check_app_permission(user)
    else:
        permitted = get_table_name(data_source, table) in get_allowed_resources_for_user(
            "Insights Table v3", user
        )

    if not permitted:
        if raise_error:
            refuse(message=frappe._("You do not have permission to access this table"))
        return False

    return True


def team_grant(data_source, table, user=None) -> list[str] | None:
    """The Table Restrictions of the team grants on this table. A row that meets any one is readable.

    An empty list means the whole table. None means no grant. Only a team that
    names the table or its data source grants it. An admin's pass through the
    team check is not a grant. Each team grants the rows its own restrictions
    allow, and one team's grant never narrows another's. So a team that grants
    without a restriction grants the whole table. The site database never asks:
    desk decides there.
    """
    from insights.insights.doctype.insights_table_v3.insights_table_v3 import get_table_name

    if not frappe.db.get_single_value("Insights Settings", "enable_permissions"):
        return None

    user = user or frappe.session.user
    if is_admin(user):
        return None

    table_name = get_table_name(data_source, table)
    restrictions = None
    for team in get_teams(user):
        team = frappe.get_cached_doc("Insights Team", team)
        if table_name not in team.get_allowed_resources("Insights Table v3"):
            continue
        rows = [
            row.table_restrictions
            for row in team.team_permissions
            if row.resource_type == "Insights Table v3" and row.resource_name == table_name
        ]
        if not rows or not all(rows):
            return []
        restrictions = [*(restrictions or []), *rows]

    return restrictions


def apply_table_restrictions(table, data_source, table_name, user=None):
    granted = team_grant(data_source, table_name, user=user)
    if not granted:
        return table

    user_permissions.record_narrowed(user or frappe.session.user)
    return table.filter(restriction_predicate(table, granted))


def restriction_predicate(table, restrictions: list[str]):
    """The Table Restrictions as one condition over `table`'s columns. A row that meets any one passes."""
    from insights.insights.doctype.insights_data_source_v3.ibis_utils import exec_with_return

    columns = {column: table[column] for column in table.schema().names}
    predicates = [exec_with_return(expression.strip(), columns) for expression in restrictions]
    return functools.reduce(operator.or_, predicates)


def check_table_restriction(table_name: str, restriction: str) -> None:
    """Throw unless `restriction` is a condition on the columns of `table_name`,
    checked by the code that applies it. A table whose columns were never
    recorded is checked when it runs."""
    import ibis
    import ibis.expr.types as ir

    from insights.insights.doctype.insights_data_source_v3.ibis.utils import get_ibis_dtype

    table = frappe.db.get_value("Insights Table v3", table_name, ["table", "columns"], as_dict=True)
    columns = frappe.parse_json(table.columns) if table and table.columns else None
    if not columns:
        return
    schema = get_ibis_dtype([{"value": c.get("name"), "description": c.get("type")} for c in columns])
    try:
        predicate = restriction_predicate(
            ibis.table({name: dtype or "string" for name, dtype in schema.items()}, name="restriction"),
            [restriction],
        )
        valid = isinstance(predicate, ir.BooleanValue)
    except Exception:
        # the sandbox's own refusal would show beside this message
        frappe.clear_last_message()
        valid = False
    if not valid:
        frappe.throw(
            frappe._(
                "The Table Restriction on {0}, {1}, is not a condition on its columns. Name a column as it is, like {2}."
            ).format(
                frappe.bold(table.table),
                frappe.bold(frappe.utils.escape_html(restriction.strip())),
                frappe.bold('status == "Open"'),
            ),
            title=frappe._("Invalid Table Restriction"),
        )


def remove_admin_role(users):
    for user in users:
        frappe.db.delete(
            "Has Role",
            {
                "parent": user,
                "parenttype": "User",
                "role": "Insights Admin",
            },
        )


def give_admin_role(users):
    for user in users:
        if not has_admin_role(user):
            u = frappe.get_doc("User", user)
            u.add_roles("Insights Admin")


def has_admin_role(user):
    return frappe.db.exists(
        "Has Role",
        {
            "parent": user,
            "parenttype": "User",
            "role": "Insights Admin",
        },
    )
