import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate


class TravelCommuteException(Document):
    """Approved exception that allows home-to-office commuting to be claimed (BR-008)."""

    def validate(self):
        if getdate(self.valid_to) < getdate(self.valid_from):
            frappe.throw(_("Valid To cannot be before Valid From."))
        if not self.approved_by:
            self.approved_by = frappe.session.user
        emp_user = frappe.db.get_value("Employee", self.employee, "user_id")
        if emp_user and emp_user == frappe.session.user:
            frappe.throw(_("You cannot approve a commute exception for yourself."))
