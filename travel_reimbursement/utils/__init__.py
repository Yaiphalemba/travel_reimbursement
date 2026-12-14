import frappe

from travel_reimbursement.constants import (
    FULL_ACCESS_ROLES,
    ON_BEHALF_ROLES,
    ROLE_FINANCE,
    SETTINGS_DT,
)


def get_settings():
    """Cached Travel Policy Settings single."""
    return frappe.get_cached_doc(SETTINGS_DT)


def user_roles(user=None):
    return set(frappe.get_roles(user or frappe.session.user))


def has_full_access(user=None):
    user = user or frappe.session.user
    return user == "Administrator" or bool(FULL_ACCESS_ROLES & user_roles(user))


def can_act_on_behalf(user=None):
    user = user or frappe.session.user
    return user == "Administrator" or bool(ON_BEHALF_ROLES & user_roles(user))


def users_with_role(role):
    """Enabled users holding `role` (excludes Administrator / Guest)."""
    users = frappe.get_all("Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent")
    if not users:
        return []
    return frappe.get_all(
        "User",
        filters={"name": ["in", list(set(users))], "enabled": 1, "user_type": "System User"},
        pluck="name",
    )


def finance_users():
    return users_with_role(ROLE_FINANCE)


def get_employee_for_user(user=None):
    user = user or frappe.session.user
    return frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, "name") or frappe.db.get_value(
        "Employee", {"user_id": user}, "name"
    )


def employee_has_field(fieldname):
    return frappe.get_meta("Employee").has_field(fieldname)


def hrms_installed():
    return "hrms" in frappe.get_installed_apps() and frappe.db.exists("DocType", "Expense Claim")
