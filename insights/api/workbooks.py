import re

import frappe
from frappe import _
from frappe.utils import cint

from insights import standard
from insights.api.list_filters import (
    get_content_filters,
    get_last_opened,
    get_shares,
    get_source_filters,
    match_operations,
    match_records,
)
from insights.decorators import insights_whitelist
from insights.permissions import user_ids_of, validate_shareable_users
from insights.telemetry import capture_share_granted
from insights.utils import DocShare, full_names, json_text

# Filters the list's filter control declares beyond the workbook's own columns
WORKBOOK_FILTERS = {
    "name": match_records("Insights Workbook", "name"),
    "query": match_records("Insights Query v3", "workbook"),
    "chart": match_records("Insights Chart v3", "workbook"),
    "dashboard": match_records("Insights Dashboard v3", "workbook"),
    "data_source": match_operations("data_source", "workbook"),
    "table_name": match_operations("table_name", "workbook"),
}


@insights_whitelist()
def get_workbooks(
    search_term: str | None = None,
    limit: int = 100,
    sources: list | None = None,
    filters: list | None = None,
):
    """Return workbooks from the chosen sources, last modified first.

    sources: any of "created" (owned by the user), "shared" (given to the user
    by someone else) and "others" (neither; only an admin reads any). Defaults
    to created and shared.
    """
    list_filters = get_content_filters(filters or [], WORKBOOK_FILTERS)
    list_filters += get_source_filters("Insights Workbook", sources)

    workbooks = frappe.get_list(
        "Insights Workbook",
        filters=list_filters,
        or_filters={"title": ["like", f"%{search_term}%"]} if search_term else None,
        fields=["name", "title", "owner", "creation", "modified"],
        order_by="modified desc",
        limit=limit,
    )

    workbook_names = [workbook["name"] for workbook in workbooks]
    # batch the share lookups into two grouped queries instead of ~2 per
    # workbook (avoids an N+1 over the whole list)
    org_shared, shared_users = get_shares("Insights Workbook", workbook_names)
    for workbook in workbooks:
        name = workbook["name"]
        if name in org_shared:
            workbook["shared_with_organization"] = True
            continue
        workbook["shared_with"] = [user for user in shared_users.get(name, []) if user != workbook["owner"]]

    data_sources = _workbook_data_sources(workbook_names)
    last_opened = get_last_opened("Insights Workbook", workbook_names)
    apps = standard.shipping_apps(workbook_names)
    roles = _dashboard_roles(workbook_names)
    owner_names = full_names({workbook["owner"] for workbook in workbooks})
    for workbook in workbooks:
        workbook["owner_name"] = owner_names.get(workbook["owner"]) or workbook["owner"]
        workbook["data_sources"] = data_sources.get(workbook["name"], [])
        workbook["last_opened"] = last_opened.get(workbook["name"])
        app = apps.get(workbook["name"])
        workbook["shipped_by"] = app and standard.app_title(app)
        workbook["shipped_by_logo"] = app and standard.app_logo_url(app)
        workbook["visible_to_roles"] = roles.get(workbook["name"], [])

    return workbooks


def _dashboard_roles(workbooks: list[str]) -> dict[str, list[str]]:
    """The roles the dashboards of each workbook show to.

    An app shares its workbook through these, not through the workbook's shares.
    A dashboard keeps its roles when its visibility moves off Roles, and they
    then show it to nobody.
    """
    if not workbooks:
        return {}
    Dashboard = frappe.qb.DocType("Insights Dashboard v3")
    HasRole = frappe.qb.DocType("Has Role")
    rows = (
        frappe.qb.from_(HasRole)
        .join(Dashboard)
        .on(HasRole.parent == Dashboard.name)
        .select(Dashboard.workbook, HasRole.role)
        .where(
            (HasRole.parenttype == "Insights Dashboard v3")
            & (HasRole.parentfield == "visible_to_roles")
            & (Dashboard.visibility == "Roles")
            & Dashboard.workbook.isin(workbooks)
        )
        .distinct()
        .orderby(HasRole.role)
        .run(as_dict=True)
    )
    roles: dict[str, list[str]] = {}
    for row in rows:
        roles.setdefault(row.workbook, []).append(row.role)
    return roles


def _workbook_data_sources(names: list[str]) -> dict[str, list[str]]:
    """Data sources each workbook's queries read, most used first."""
    counts: dict[str, dict[str, int]] = {}
    for query in frappe.get_all(
        "Insights Query v3", filters={"workbook": ["in", names]}, fields=["workbook", "operations"]
    ):
        for source in re.findall(r'"data_source": "([^"]+)"', json_text(query.operations)):
            sources = counts.setdefault(query.workbook, {})
            sources[source] = sources.get(source, 0) + 1
    return {name: sorted(sources, key=sources.get, reverse=True) for name, sources in counts.items()}


@insights_whitelist()
def import_workbook(workbook: dict | str):
    from insights.insights.doctype.insights_workbook.insights_workbook import import_workbook

    return import_workbook(workbook)


@insights_whitelist()
def is_workbook_file(workbook: dict | str):
    """Whether a pasted file is an importable workbook."""
    from insights.insights.doctype.insights_workbook.insights_workbook import is_workbook_file

    return is_workbook_file(workbook)


@insights_whitelist(role="Insights Admin")
def get_export_modules():
    """Modules the "Export to app…" dialog can export a workbook into."""
    from insights import standard

    return standard.export_modules()


@insights_whitelist()
def get_share_permissions(workbook_name: str):
    if not frappe.has_permission("Insights Workbook", ptype="share", doc=workbook_name):
        frappe.throw(_("You do not have permission to share this workbook"), frappe.PermissionError)

    DocShare = frappe.qb.DocType("DocShare")
    User = frappe.qb.DocType("User")

    user_permissions = (
        frappe.qb.from_(DocShare)
        .left_join(User)
        .on(DocShare.user == User.name)
        .select(
            DocShare.user,
            DocShare.read,
            DocShare.write,
            DocShare.share,
            User.email,
            User.full_name,
            User.user_image,
        )
        .where(DocShare.share_doctype == "Insights Workbook")
        .where(DocShare.share_name == workbook_name)
        .where(DocShare.everyone == 0)
        .run(as_dict=True)
    )
    owner = frappe.db.get_value("Insights Workbook", workbook_name, "owner")
    owner_info = frappe.db.get_value("User", owner, ["email", "full_name", "user_image"], as_dict=True) or {}
    user_permissions.append(
        {
            "user": owner,
            "email": owner_info.get("email"),
            "full_name": owner_info.get("full_name"),
            "user_image": owner_info.get("user_image"),
            "read": 1,
            "write": 1,
        }
    )

    public_docshare = frappe.db.get_value(
        "DocShare",
        filters={
            "share_doctype": "Insights Workbook",
            "share_name": workbook_name,
            "everyone": 1,
        },
        fieldname=["read", "write"],
        as_dict=True,
    )
    organization_access = None
    if public_docshare:
        organization_access = "edit" if public_docshare["write"] else "view"

    return {
        "user_permissions": user_permissions,
        "organization_access": organization_access,
    }


@insights_whitelist()
def update_share_permissions(
    workbook_name: str, user_permissions: list, organization_access: str | None = None
):
    if not frappe.has_permission("Insights Workbook", ptype="share", doc=workbook_name):
        frappe.throw(_("You do not have permission to share this workbook"), frappe.PermissionError)

    existing_shares = frappe.get_all(
        "DocShare",
        filters={
            "share_doctype": "Insights Workbook",
            "share_name": workbook_name,
        },
        fields=["name", "user", "everyone", "read", "write"],
    )

    user_ids = user_ids_of(
        [permission["user"] for permission in user_permissions],
        holders={share.user for share in existing_shares}
        | {frappe.db.get_value("Insights Workbook", workbook_name, "owner")},
    )
    # The dialog posts back every share it showed, so validate only a new
    # person or a raised access level. Otherwise a kept share with someone who
    # has left Insights would block every later save. A removed person keeps a
    # row with no access, so giving access back counts as raising it.
    held = {share.user: access_level(share) for share in existing_shares if share.user}
    validate_shareable_users(
        {
            permission["user"]: user_ids[permission["user"]]
            for permission in user_permissions
            if access_level(permission) > (held.get(user_ids[permission["user"]]) or 0)
        }
    )
    user_permissions = [
        {**permission, "user": user_ids[permission["user"]]}
        for permission in user_permissions
        if user_ids[permission["user"]]
    ]
    allowed_users = {permission["user"] for permission in user_permissions}
    for share in existing_shares:
        if share.user and share.user not in allowed_users:
            frappe.delete_doc("DocShare", share.name, ignore_permissions=True)

    shared_users = {share.user for share in existing_shares if share.user}
    shared_with_organization = any(share.everyone for share in existing_shares)

    for permission in user_permissions:
        doc = DocShare.get_or_create_doc(
            share_doctype="Insights Workbook",
            share_name=workbook_name,
            user=permission["user"],
        )
        doc.read = permission["read"]
        doc.write = permission["write"]
        doc.notify_by_email = 0
        doc.save(ignore_permissions=True)

    public_docshare = DocShare.get_or_create_doc(
        share_doctype="Insights Workbook",
        share_name=workbook_name,
        everyone=1,
    )
    if organization_access:
        public_docshare.read = 1
        public_docshare.write = organization_access == "edit"
        public_docshare.notify_by_email = 0
        public_docshare.save(ignore_permissions=True)
    elif public_docshare.name:
        public_docshare.delete(ignore_permissions=True)

    newly_shared = allowed_users - shared_users
    if newly_shared:
        capture_share_granted("workbook", "user", len(newly_shared))
    if organization_access and not shared_with_organization:
        capture_share_granted("workbook", "org", 1)


def access_level(share) -> int:
    """0 for none, 1 for view, 2 for edit. The dialog posts edit as write
    without read, and a removed person as neither."""
    if cint(share.get("write")):
        return 2
    return 1 if cint(share.get("read")) else 0


# folder Management APIs


@insights_whitelist()
def create_folder(workbook: str, title: str, folder_type: str):
    """Create a new folder in workbook"""
    if not frappe.has_permission("Insights Workbook", ptype="write", doc=workbook):
        frappe.throw(_("You do not have permission to modify this workbook"), frappe.PermissionError)

    current_folders = frappe.db.count("Insights Folder", filters={"workbook": workbook, "type": folder_type})

    folder = frappe.new_doc("Insights Folder")
    folder.workbook = workbook
    folder.title = title
    folder.type = folder_type
    folder.sort_order = current_folders
    folder.insert()

    return folder.name


@insights_whitelist()
def rename_folder(folder_name: str, new_title: str):
    """Rename a folder"""
    folder = frappe.get_doc("Insights Folder", folder_name)
    if not frappe.has_permission("Insights Workbook", ptype="write", doc=folder.workbook):
        frappe.throw(_("You do not have permission to modify this workbook"), frappe.PermissionError)

    folder.title = new_title
    folder.save()

    return folder.name


@insights_whitelist()
def delete_folder(folder_name: str, move_items_to_root: bool = True):
    """Delete folder and move items to root"""
    folder = frappe.get_doc("Insights Folder", folder_name)
    if not frappe.has_permission("Insights Workbook", ptype="write", doc=folder.workbook):
        frappe.throw(_("You do not have permission to modify this workbook"), frappe.PermissionError)

    if move_items_to_root:
        # move all queries to root
        frappe.db.set_value(
            "Insights Query v3",
            {"folder": folder_name},
            "folder",
            None,
            update_modified=False,
        )
        # move all charts to root
        frappe.db.set_value(
            "Insights Chart v3",
            {"folder": folder_name},
            "folder",
            None,
            update_modified=False,
        )

    frappe.delete_doc("Insights Folder", folder_name)


@insights_whitelist()
def toggle_folder_expanded(folder_name: str, is_expanded: bool):
    """Toggle folder expanded state"""
    folder = frappe.get_doc("Insights Folder", folder_name)
    if not frappe.has_permission("Insights Workbook", ptype="read", doc=folder.workbook):
        frappe.throw(_("You do not have permission to modify this workbook"), frappe.PermissionError)

    folder.db_set("is_expanded", is_expanded, update_modified=False)


ITEM_DOCTYPES = {
    "folder": "Insights Folder",
    "query": "Insights Query v3",
    "chart": "Insights Chart v3",
}


def item_workbook(doctype: str, name) -> str | None:
    """The workbook holding this row, or None if the row is gone.

    The write goes straight to the row, so the permission query that scopes the
    read never sees it - this read is what scopes the write. A dict is not a
    name: `frappe.db` reads one as a filter set and would match every row.

    Gone and held by someone else are different answers, and the callers want
    different things from each, so this reports and they decide.
    """
    if not isinstance(name, str):
        frappe.throw(_("{0} is not the name of a {1}").format(name, doctype))

    return frappe.db.get_value(doctype, name, "workbook")


def refuse_another_workbooks_item(doctype: str, name, holder: str | None, workbook: str) -> None:
    """A row this workbook does not hold is not this caller's to write."""
    if holder != workbook:
        frappe.throw(
            _("{0} {1} does not belong to this workbook").format(doctype, name),
            frappe.PermissionError,
        )


@insights_whitelist()
def move_item_to_folder(item_type: str, item_name: str, folder_name: str | None = None):
    """Move a query/chart to a folder"""
    doctype = ITEM_DOCTYPES.get(item_type)
    if not doctype or doctype == "Insights Folder":
        frappe.throw(_("{0} is not a movable item type").format(item_type))

    item = frappe.get_doc(doctype, item_name)

    if not frappe.has_permission("Insights Workbook", ptype="write", doc=item.workbook):
        frappe.throw(_("You do not have permission to modify this workbook"), frappe.PermissionError)

    if folder_name:
        holder = item_workbook("Insights Folder", folder_name)
        if holder is None:
            frappe.throw(_("Insights Folder {0} not found").format(folder_name))
        refuse_another_workbooks_item("Insights Folder", folder_name, holder, item.workbook)

    item.db_set("folder", folder_name, update_modified=False)


@insights_whitelist(methods=["POST"])
def update_sort_orders(workbook: str, items: list):
    """Order a workbook's own queries, charts and folders"""
    if not frappe.has_permission("Insights Workbook", ptype="write", doc=workbook):
        frappe.throw(_("You do not have permission to modify this workbook"), frappe.PermissionError)

    for item in items:
        doctype = ITEM_DOCTYPES.get(item.get("type"))
        if not doctype:
            frappe.throw(_("{0} is not a workbook item type").format(item.get("type")))

        sort_order = item.get("sort_order")
        if not isinstance(sort_order, int):
            frappe.throw(_("{0} is not a sort order").format(sort_order))

        # the client sends the whole list after a drag, so it can name an item
        # someone else has since deleted. That item has nothing to order.
        holder = item_workbook(doctype, item.get("name"))
        if holder is None:
            continue

        refuse_another_workbooks_item(doctype, item["name"], holder, workbook)

        values = {"sort_order": sort_order}
        if doctype != "Insights Folder":
            folder = item.get("folder")
            if folder:
                # a deleted folder leaves its items at the root, which is what
                # `delete_folder` does. One held by another workbook is refused,
                # because dropping the item at the root would hide the refusal.
                folder_holder = item_workbook("Insights Folder", folder)
                if folder_holder is None:
                    folder = None
                else:
                    refuse_another_workbooks_item("Insights Folder", folder, folder_holder, workbook)
            values["folder"] = folder

        frappe.db.set_value(doctype, item["name"], values, update_modified=False)
