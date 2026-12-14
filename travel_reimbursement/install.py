"""Idempotent setup: roles, workflow, seed rates, Expense Claim Types.

before_install : roles (so DocPerm rows resolve cleanly)
after_install  : everything else
after_migrate  : re-runs the safe/idempotent parts (never overwrites admin edits)
"""
import frappe
from frappe.utils import getdate, today

from travel_reimbursement.constants import (
    CANCELLED,
    CLAIM_DT,
    DRAFT,
    FINANCE_APPROVED,
    MANAGER_APPROVED,
    PROCESSED,
    REJECTED,
    RETURNED,
    ROLE_ADMIN,
    ROLE_APPROVER,
    ROLE_EMPLOYEE,
    ROLE_FINANCE,
    ROLES,
    SUBMITTED,
    WORKFLOW_NAME,
)

STATE_STYLES = {
    DRAFT: "",
    SUBMITTED: "Primary",
    MANAGER_APPROVED: "Info",
    FINANCE_APPROVED: "Success",
    PROCESSED: "Success",
    RETURNED: "Warning",
    REJECTED: "Danger",
    CANCELLED: "Danger",
}
ACTIONS = ("Submit", "Resubmit", "Approve", "Return for Correction", "Reject", "Mark Processed", "Cancel")

# (doc_status, allow_edit role)
STATES = [
    (DRAFT, 0, ROLE_EMPLOYEE),
    (SUBMITTED, 0, ROLE_APPROVER),
    (MANAGER_APPROVED, 0, ROLE_FINANCE),
    (FINANCE_APPROVED, 1, ROLE_FINANCE),
    (PROCESSED, 1, ROLE_FINANCE),
    (RETURNED, 0, ROLE_EMPLOYEE),
    (REJECTED, 0, ROLE_ADMIN),
    (CANCELLED, 2, ROLE_ADMIN),
]
# (from, action, to, role, allow_self_approval)
TRANSITIONS = [
    (DRAFT, "Submit", SUBMITTED, ROLE_EMPLOYEE, 1),
    (RETURNED, "Resubmit", SUBMITTED, ROLE_EMPLOYEE, 1),
    (SUBMITTED, "Approve", MANAGER_APPROVED, ROLE_APPROVER, 0),
    (SUBMITTED, "Return for Correction", RETURNED, ROLE_APPROVER, 0),
    (SUBMITTED, "Reject", REJECTED, ROLE_APPROVER, 0),
    (MANAGER_APPROVED, "Approve", FINANCE_APPROVED, ROLE_FINANCE, 0),
    (MANAGER_APPROVED, "Return for Correction", RETURNED, ROLE_FINANCE, 0),
    (MANAGER_APPROVED, "Reject", REJECTED, ROLE_FINANCE, 0),
    (FINANCE_APPROVED, "Mark Processed", PROCESSED, ROLE_FINANCE, 0),
    (FINANCE_APPROVED, "Cancel", CANCELLED, ROLE_ADMIN, 1),
    (PROCESSED, "Cancel", CANCELLED, ROLE_ADMIN, 1),
]

EXPENSE_TYPES = {
    "mileage": "Travel - Mileage",
    "fare": "Travel - Public Transport",
    "toll": "Travel - Toll and Parking",
}
MODE_TO_TYPE = {
    "Car": "mileage",
    "Two-Wheeler": "mileage",
    "Toll": "toll",
    "Parking": "toll",
}


def before_install():
    ensure_roles()


def after_install():
    ensure_roles()
    ensure_workflow_masters()
    ensure_workflow()
    seed_rates()
    ensure_expense_claim_types()
    seed_settings_mapping()


def after_migrate():
    ensure_roles()
    ensure_workflow_masters()
    ensure_workflow()
    ensure_expense_claim_types()


# ---------------------------------------------------------------------------
def ensure_roles():
    for role in ROLES:
        if not frappe.db.exists("Role", role):
            frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
                ignore_permissions=True
            )


def ensure_workflow_masters():
    for state, style in STATE_STYLES.items():
        if not frappe.db.exists("Workflow State", state):
            frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state, "style": style}).insert(
                ignore_permissions=True
            )
    for action in ACTIONS:
        if not frappe.db.exists("Workflow Action Master", action):
            frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
                ignore_permissions=True
            )


def ensure_workflow():
    """Create the approval workflow once. Admin edits to it are never overwritten."""
    if frappe.db.exists("Workflow", WORKFLOW_NAME) or not frappe.db.exists("DocType", CLAIM_DT):
        return
    frappe.get_doc(
        {
            "doctype": "Workflow",
            "workflow_name": WORKFLOW_NAME,
            "document_type": CLAIM_DT,
            "is_active": 1,
            "override_status": 0,
            "send_email_alert": 1,
            "workflow_state_field": "workflow_state",
            "states": [
                {"state": s, "doc_status": str(ds), "allow_edit": role} for s, ds, role in STATES
            ],
            "transitions": [
                {
                    "state": frm,
                    "action": action,
                    "next_state": to,
                    "allowed": role,
                    "allow_self_approval": self_ok,
                }
                for frm, action, to, role, self_ok in TRANSITIONS
            ],
        }
    ).insert(ignore_permissions=True)


def seed_rates():
    """Initial records only (Tech doc 5): rates are data, edit them in Travel Rate Master."""
    if frappe.db.count("Travel Rate Master"):
        return
    start = getdate(today()).replace(month=1, day=1)
    for mode, rate in (("Car", 15), ("Two-Wheeler", 7)):
        frappe.get_doc(
            {
                "doctype": "Travel Rate Master",
                "travel_mode": mode,
                "rate": rate,
                "effective_from": start,
                "enabled": 1,
                "remarks": "Initial rate seeded at install (Travel & Local Conveyance Policy).",
            }
        ).insert(ignore_permissions=True)


def ensure_expense_claim_types():
    """Create placeholder Expense Claim Types if HRMS is present.

    Finance still has to add the default account per company on each type.
    """
    if not frappe.db.exists("DocType", "Expense Claim Type"):
        return
    for name in EXPENSE_TYPES.values():
        if not frappe.db.exists("Expense Claim Type", name):
            frappe.get_doc(
                {"doctype": "Expense Claim Type", "expense_type": name, "description": "Created by Travel Reimbursement app"}
            ).insert(ignore_permissions=True)


def seed_settings_mapping():
    from travel_reimbursement.constants import ALL_MODES

    settings = frappe.get_doc("Travel Policy Settings")
    if settings.get("expense_mappings"):
        return
    for mode in ALL_MODES:
        key = MODE_TO_TYPE.get(mode, "fare")
        settings.append("expense_mappings", {"travel_mode": mode, "expense_claim_type": EXPENSE_TYPES[key]})
    settings.save(ignore_permissions=True)


def assign_employee_role():
    """Optional helper: bench --site <site> execute travel_reimbursement.install.assign_employee_role

    Gives 'Travel Employee' to every enabled user that is linked to an Employee.
    """
    users = frappe.get_all("Employee", filters={"user_id": ["is", "set"], "status": "Active"}, pluck="user_id")
    count = 0
    for user in set(users):
        doc = frappe.get_doc("User", user)
        if ROLE_EMPLOYEE not in [r.role for r in doc.roles]:
            doc.append("roles", {"role": ROLE_EMPLOYEE})
            doc.save(ignore_permissions=True)
            count += 1
    frappe.db.commit()
    print(f"Travel Employee role added to {count} user(s).")
