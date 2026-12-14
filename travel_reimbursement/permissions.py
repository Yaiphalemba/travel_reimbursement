"""Row-level scoping for claims, exceptions and (transitively) evidence files.

Frappe serves private attachments only to users who can read the document the
file is attached to, so scoping the claim also scopes its evidence.
"""
import frappe

from travel_reimbursement.constants import CLAIM_DT, DRAFT
from travel_reimbursement.utils import has_full_access


def claim_scope_sql(ref, user=None):
    """SQL fragment limiting rows to what `user` may see.

    `ref` is the table alias or backticked table name of the claim table.
    Returns "" for full-access users.
    """
    user = user or frappe.session.user
    if has_full_access(user):
        return ""
    u = frappe.db.escape(user)
    return (
        f"({ref}.employee_user = {u} or {ref}.owner = {u} or "
        f"({ref}.manager_approver = {u} and ifnull({ref}.workflow_state, '{DRAFT}') != '{DRAFT}'))"
    )


def claim_query_conditions(user=None, doctype=None):
    return claim_scope_sql(f"`tab{CLAIM_DT}`", user)


def exception_query_conditions(user=None, doctype=None):
    user = user or frappe.session.user
    if has_full_access(user):
        return ""
    u = frappe.db.escape(user)
    return (
        f"(`tabTravel Claim Exception`.employee_user = {u} or exists ("
        f"select 1 from `tab{CLAIM_DT}` c where c.name = `tabTravel Claim Exception`.claim "
        f"and c.manager_approver = {u} and ifnull(c.workflow_state, '{DRAFT}') != '{DRAFT}'))"
    )


def _is_new(doc):
    is_new = getattr(doc, "is_new", None)
    return bool(is_new()) if callable(is_new) else not doc.get("name")


def claim_has_permission(doc, ptype=None, user=None, **kwargs):
    """Return False to deny; None to defer to the standard role permissions."""
    user = user or frappe.session.user
    if has_full_access(user):
        return None
    if ptype == "create" or _is_new(doc):
        return None  # controller forces employee == current user for non-HR
    if doc.get("employee_user") == user or doc.get("owner") == user:
        return None
    if doc.get("manager_approver") == user and (doc.get("workflow_state") or DRAFT) != DRAFT:
        return None
    return False


def exception_has_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    if has_full_access(user) or _is_new(doc):
        return None
    if doc.get("employee_user") == user:
        return None
    claim = doc.get("claim")
    if claim and frappe.db.get_value(CLAIM_DT, claim, "manager_approver") == user:
        state = frappe.db.get_value(CLAIM_DT, claim, "workflow_state") or DRAFT
        if state != DRAFT:
            return None
    return False
