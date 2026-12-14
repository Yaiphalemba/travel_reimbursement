"""Whitelisted methods used by the form scripts and integrations (Tech doc 13)."""
import frappe
from frappe import _
from frappe.utils import flt, getdate, today

from travel_reimbursement.constants import (
    CLAIM_DT,
    FINANCE_APPROVED,
    MILEAGE_MODES,
    PROCESSED,
    REJECTED,
    ROLE_FINANCE,
)
from travel_reimbursement.utils import (
    employee_has_field,
    get_employee_for_user,
    get_settings,
    has_full_access,
    hrms_installed,
    user_roles,
)
from travel_reimbursement.utils.payments import get_payment_documents, sync_claim_payment
from travel_reimbursement.utils.rate_engine import get_effective_rate


@frappe.whitelist()
def get_my_employee():
    return get_employee_for_user()


@frappe.whitelist()
def get_claim_defaults(employee):
    """Header defaults for the form (approver is re-resolved server-side on save)."""
    if not employee:
        return {}
    fields = ["employee_name", "department", "company", "user_id", "reports_to"]
    if employee_has_field("payroll_cost_center"):
        fields.append("payroll_cost_center")
    if employee_has_field("expense_approver"):
        fields.append("expense_approver")
    emp = frappe.db.get_value("Employee", employee, fields, as_dict=True)
    if not emp:
        return {}
    approver = emp.get("expense_approver")
    if not approver and emp.reports_to:
        approver = frappe.db.get_value("Employee", emp.reports_to, "user_id")
    if not approver or approver == emp.user_id:
        approver = get_settings().default_manager_approver
    return {
        "employee_name": emp.employee_name,
        "department": emp.department,
        "company": emp.company,
        "employee_user": emp.user_id,
        "cost_center": emp.get("payroll_cost_center"),
        "manager_approver": None if approver == emp.user_id else approver,
    }


@frappe.whitelist()
def get_applicable_rate(travel_mode, trip_date, company=None, department=None):
    """Read-only rate lookup (preview only; the server recalculates on save)."""
    if travel_mode not in MILEAGE_MODES:
        return None
    row = get_effective_rate(travel_mode, trip_date, company, department)
    return {"rate": flt(row.rate), "rate_master": row.name} if row else None


@frappe.whitelist()
def get_policy_snapshot():
    s = get_settings()
    return {
        "evidence_reminder": s.evidence_reminder,
        "declaration_text": s.declaration_text,
        "allowed_file_extensions": s.allowed_file_extensions,
        "max_attachment_size_mb": s.max_attachment_size_mb,
        "allow_self_declaration": s.allow_self_declaration_without_evidence,
        "mileage_modes": list(MILEAGE_MODES),
        "hrms": bool(hrms_installed()),
        "is_finance": ROLE_FINANCE in user_roles() or has_full_access(),
    }


@frappe.whitelist()
def create_corrected_claim(claim_name):
    """Rejected claims stay closed (history preserved); this opens a corrected Draft copy."""
    claim = frappe.get_doc(CLAIM_DT, claim_name)
    claim.check_permission("read")
    if claim.workflow_state != REJECTED:
        frappe.throw(_("Only Rejected claims can be copied for correction. Returned claims can simply be edited."))
    if frappe.session.user not in (claim.employee_user, claim.owner) and not has_full_access():
        frappe.throw(_("Only the claimant can create a corrected claim."))

    new = frappe.copy_doc(claim)
    new.corrected_from = claim.name
    new.workflow_state = None
    new.declaration_accepted = 0
    for field in (
        "return_reason", "rejection_reason", "manager_remarks", "finance_remarks",
        "expense_claim", "payment_reference", "payment_date", "processed_on", "last_action_on",
    ):
        new.set(field, None)
    for line in new.lines:
        line.evidence_verification_status = "Pending"
    new.insert()
    return new.name


@frappe.whitelist()
def create_expense_claim(claim_name):
    """Finance helper: map an approved claim into a standard HRMS Expense Claim (draft)."""
    claim = frappe.get_doc(CLAIM_DT, claim_name)
    claim.check_permission("write")
    if ROLE_FINANCE not in user_roles() and not has_full_access():
        frappe.throw(_("Only Travel Finance can create the Expense Claim."))
    if claim.workflow_state not in (FINANCE_APPROVED, PROCESSED):
        frappe.throw(_("The claim must be Finance Approved first."))
    if claim.expense_claim:
        frappe.throw(_("Expense Claim {0} already exists for this claim.").format(claim.expense_claim))
    if not hrms_installed():
        frappe.throw(
            _("HRMS is not installed on this site, so there is no Expense Claim doctype. Record the Payment Reference instead.")
        )

    settings = get_settings()
    mapping = {m.travel_mode: m.expense_claim_type for m in settings.get("expense_mappings") or []}
    ec = frappe.new_doc("Expense Claim")
    ec.employee = claim.employee
    ec.company = claim.company
    ec.posting_date = getdate(today())
    ec.expense_approver = claim.manager_approver
    ec.cost_center = claim.cost_center
    if claim.project:
        ec.project = claim.project
    ec.remark = _("Generated from Travel Reimbursement Claim {0}").format(claim.name)
    payable = frappe.get_cached_value("Company", claim.company, "default_payable_account")
    if payable:
        ec.payable_account = payable

    for line in claim.lines:
        expense_type = mapping.get(line.travel_mode)
        if not expense_type or not frappe.db.exists("Expense Claim Type", expense_type):
            frappe.throw(
                _("Map '{0}' to an existing Expense Claim Type in Travel Policy Settings (Accounting section).").format(
                    line.travel_mode
                )
            )
        if flt(line.sanctioned_amount) <= 0:
            continue
        ec.append(
            "expenses",
            {
                "expense_date": line.trip_date,
                "expense_type": expense_type,
                "description": f"{line.travel_mode}: {line.origin} -> {line.destination} | {line.business_purpose} ({claim.name})",
                "amount": flt(line.amount),
                "sanctioned_amount": flt(line.sanctioned_amount),
                "cost_center": line.cost_center or claim.cost_center,
            },
        )
    if not ec.get("expenses"):
        frappe.throw(_("Nothing to reimburse: every line has a zero sanctioned amount."))
    ec.insert()
    claim.db_set("expense_claim", ec.name, update_modified=False)
    claim.add_comment("Info", _("Expense Claim {0} created by {1}.").format(ec.name, frappe.session.user))
    return ec.name


@frappe.whitelist()
def get_payment_status(claim_name):
    """What the Finance buttons need: Expense Claim state + payment documents.

    Also syncs Payment Reference / Payment Date from submitted payments, so the
    claim is correct even if a payment was made before this app saw it.
    """
    claim = frappe.get_doc(CLAIM_DT, claim_name)
    claim.check_permission("read")
    out = {"expense_claim": claim.expense_claim, "payments": [], "can_create_payment": False, "synced": False}
    if not claim.expense_claim or not hrms_installed():
        return out
    ec = frappe.db.get_value("Expense Claim", claim.expense_claim, ["docstatus", "status"], as_dict=True)
    if not ec:
        return out
    out["payments"] = [{"doctype": d.doctype, "name": d.name} for d in get_payment_documents(claim.expense_claim)]
    out["can_create_payment"] = ec.docstatus == 1 and ec.status not in ("Paid", "Rejected", "Cancelled")
    out["synced"] = sync_claim_payment(claim.name)
    return out


@frappe.whitelist()
def make_payment_entry(claim_name):
    """Unsaved Payment Entry (or Journal Entry, per Accounts Settings) for the claim's Expense Claim.

    Uses HRMS' own builder so party, accounts and references match a Payment Entry
    created from the Expense Claim itself. Returned unsaved so Finance picks the bank/mode.
    """
    claim = frappe.get_doc(CLAIM_DT, claim_name)
    claim.check_permission("write")
    if ROLE_FINANCE not in user_roles() and not has_full_access():
        frappe.throw(_("Only Travel Finance can create the payment."))
    if not claim.expense_claim:
        frappe.throw(_("Create the Expense Claim first."))
    if not hrms_installed():
        frappe.throw(_("HRMS is not installed on this site."))
    ec = frappe.db.get_value("Expense Claim", claim.expense_claim, ["docstatus", "status"], as_dict=True)
    if not ec or ec.docstatus != 1:
        frappe.throw(_("Submit Expense Claim {0} first; payments can only be made against a submitted Expense Claim.").format(claim.expense_claim))
    if ec.status in ("Paid", "Rejected", "Cancelled"):
        frappe.throw(_("Expense Claim {0} is already {1}.").format(claim.expense_claim, ec.status))

    via_journal = (
        frappe.get_meta("Accounts Settings").has_field("make_payment_via_journal_entry")
        and frappe.db.get_single_value("Accounts Settings", "make_payment_via_journal_entry")
    )
    try:
        if via_journal:
            from hrms.hr.doctype.expense_claim.expense_claim import make_bank_entry as builder
        else:
            from hrms.overrides.employee_payment_entry import get_payment_entry_for_employee as builder
    except ImportError:
        frappe.throw(_("This HRMS version does not expose the payment builder. Create the Payment Entry from the Expense Claim instead."))
    return builder("Expense Claim", claim.expense_claim)
