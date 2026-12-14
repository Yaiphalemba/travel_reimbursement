import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate

from travel_reimbursement.constants import MILEAGE_MODES
from travel_reimbursement.utils.rate_engine import FAR_FUTURE, last_used_trip_date, rate_has_been_used

LOCKED_WHEN_USED = ("travel_mode", "rate", "effective_from", "company", "department")


class TravelRateMaster(Document):
    def validate(self):
        if self.travel_mode not in MILEAGE_MODES:
            frappe.throw(_("Rates apply to mileage modes only: {0}.").format(", ".join(MILEAGE_MODES)))
        if flt(self.rate) <= 0:
            frappe.throw(_("Rate must be greater than zero."))
        if self.effective_to and getdate(self.effective_to) < getdate(self.effective_from):
            frappe.throw(_("Effective To cannot be before Effective From."))
        self.validate_overlap()
        self.validate_used_record()

    def validate_overlap(self):
        if not self.enabled:
            return
        clash = frappe.db.sql(
            """
            select name from `tabTravel Rate Master`
            where enabled = 1 and name != %(name)s and travel_mode = %(mode)s
              and ifnull(company, '') = %(company)s and ifnull(department, '') = %(department)s
              and effective_from <= %(to)s and ifnull(effective_to, %(far)s) >= %(from)s
            limit 1
            """,
            {
                "name": self.name or "",
                "mode": self.travel_mode,
                "company": self.company or "",
                "department": self.department or "",
                "from": getdate(self.effective_from),
                "to": getdate(self.effective_to) if self.effective_to else FAR_FUTURE,
                "far": FAR_FUTURE,
            },
        )
        if clash:
            frappe.throw(
                _("Overlaps with {0} for the same mode and scope. End that record first (set Effective To) and then add the new one.").format(
                    clash[0][0]
                )
            )

    def validate_used_record(self):
        """A rate already stamped on claim lines is history: only 'end it' is allowed."""
        before = self.get_doc_before_save()
        if self.is_new() or not before or not rate_has_been_used(self.name):
            return
        for field in LOCKED_WHEN_USED:
            old, new = before.get(field), self.get(field)
            if field == "rate":
                changed = flt(old) != flt(new)
            elif field == "effective_from":
                changed = getdate(old) != getdate(new)
            else:
                changed = (old or "") != (new or "")
            if changed:
                frappe.throw(
                    _("{0} cannot be changed because this rate is already used by claims. Set Effective To and create a new Rate Master record instead.").format(
                        self.meta.get_label(field)
                    )
                )
        last_used = last_used_trip_date(self.name)
        if self.effective_to and last_used and getdate(self.effective_to) < getdate(last_used):
            frappe.throw(_("Effective To cannot be before {0}, the latest trip that used this rate.").format(last_used))
        if not self.enabled:
            frappe.throw(_("This rate is used by claims and cannot be disabled. Set Effective To instead."))

    def on_trash(self):
        if rate_has_been_used(self.name):
            frappe.throw(_("This rate is used by claims and cannot be deleted (rate history must be preserved)."))
