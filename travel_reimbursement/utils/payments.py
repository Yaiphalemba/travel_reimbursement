"""Link a claim to the payment documents of its HRMS Expense Claim.

Payment Reference / Payment Date on the claim are *derived* from submitted
Payment Entries (or Journal Entries) that reference the claim's Expense Claim.
"""
import frappe
from frappe import _
from frappe.utils import getdate

from travel_reimbursement.constants import CLAIM_DT


def get_payment_documents(expense_claim):
    """Submitted Payment Entries / Journal Entries paying `expense_claim`, oldest first."""
    if not expense_claim:
        return []
    docs = frappe.db.sql(
        """
        select distinct pe.name, pe.posting_date, 'Payment Entry' as doctype
        from `tabPayment Entry` pe
        inner join `tabPayment Entry Reference` r on r.parent = pe.name
        where r.reference_doctype = 'Expense Claim' and r.reference_name = %(ec)s and pe.docstatus = 1
        """,
        {"ec": expense_claim},
        as_dict=True,
    )
    docs += frappe.db.sql(
        """
        select distinct je.name, je.posting_date, 'Journal Entry' as doctype
        from `tabJournal Entry` je
        inner join `tabJournal Entry Account` a on a.parent = je.name
        where a.reference_type = 'Expense Claim' and a.reference_name = %(ec)s and je.docstatus = 1
        """,
        {"ec": expense_claim},
        as_dict=True,
    )
    return sorted(docs, key=lambda d: (str(d.posting_date), d.name))


def sync_claim_payment(claim_name, removed=None):
    """Fill Payment Reference / Payment Date from the Expense Claim's payments.

    `removed` is the name of a payment document that was just cancelled; it is taken
    out of the reference so a cancelled payment is never shown as the reference.
    Returns True if the claim changed.
    """
    claim = frappe.db.get_value(
        CLAIM_DT, claim_name, ["expense_claim", "payment_reference", "payment_date", "docstatus"], as_dict=True
    )
    if not claim or claim.docstatus != 1 or not claim.expense_claim:
        return False

    current = (claim.payment_reference or "").strip()
    docs = get_payment_documents(claim.expense_claim)
    if docs:
        new_ref = ", ".join(d.name for d in docs)[:140]
        new_date = max(getdate(d.posting_date) for d in docs)
    elif removed and removed in current:
        parts = [p.strip() for p in current.split(",") if p.strip() and p.strip() != removed]
        new_ref = ", ".join(parts) or None
        new_date = getdate(claim.payment_date) if (parts and claim.payment_date) else None
    else:
        return False  # nothing to derive; leave any manual reference (e.g. a bank UTR) alone

    old_date = getdate(claim.payment_date) if claim.payment_date else None
    if (new_ref or "") == current and new_date == old_date:
        return False

    frappe.db.set_value(
        CLAIM_DT, claim_name, {"payment_reference": new_ref, "payment_date": new_date}, update_modified=False
    )
    frappe.get_doc(CLAIM_DT, claim_name).add_comment(
        "Info", _("Payment Reference updated from Expense Claim payments: {0}").format(new_ref or "-")
    )
    return True


def on_payment_doc_change(doc, method=None):
    """doc_events handler for Payment Entry / Journal Entry (on_submit, on_cancel)."""
    try:
        if doc.doctype == "Payment Entry":
            claims = {r.reference_name for r in doc.get("references") or [] if r.reference_doctype == "Expense Claim"}
        elif doc.doctype == "Journal Entry":
            claims = {r.reference_name for r in doc.get("accounts") or [] if r.reference_type == "Expense Claim"}
        else:
            return
        for expense_claim in claims:
            claim = frappe.db.get_value(CLAIM_DT, {"expense_claim": expense_claim}, "name")
            if claim:
                sync_claim_payment(claim, removed=doc.name if method == "on_cancel" else None)
    except Exception:
        # never block accounting because of a reference-sync problem
        frappe.log_error(title="Travel Reimbursement: payment reference sync failed")
