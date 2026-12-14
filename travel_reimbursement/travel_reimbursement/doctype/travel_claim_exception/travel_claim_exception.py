import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from travel_reimbursement.utils.exceptions import refresh_open_count

CLOSED = ("Resolved", "Waived", "Auto-Cleared")


class TravelClaimException(Document):
    def validate(self):
        if self.claim:
            claim = frappe.db.get_value(
                "Travel Reimbursement Claim",
                self.claim,
                ["employee", "employee_name", "employee_user"],
                as_dict=True,
            )
            if claim:
                self.employee, self.employee_name, self.employee_user = (
                    claim.employee,
                    claim.employee_name,
                    claim.employee_user,
                )
        before = self.get_doc_before_save()
        if self.status in ("Resolved", "Waived") and (not before or before.status != self.status):
            if not (self.resolution or "").strip():
                frappe.throw(_("Resolution notes are required to resolve or waive an exception."))
            if self.employee_user and self.employee_user == frappe.session.user:
                frappe.throw(_("You cannot resolve an exception on your own claim."))
            self.reviewer = frappe.session.user
            self.resolved_on = now_datetime()
        if self.status in ("Open", "Under Review"):
            self.resolved_on = None

    def on_update(self):
        if self.claim and frappe.db.exists("Travel Reimbursement Claim", self.claim):
            refresh_open_count(self.claim)

    def on_trash(self):
        if self.status not in CLOSED and self.source == "Validation":
            frappe.throw(_("Open validation exceptions cannot be deleted; resolve or waive them."))
