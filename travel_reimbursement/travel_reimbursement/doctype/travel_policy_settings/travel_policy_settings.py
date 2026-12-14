import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt


class TravelPolicySettings(Document):
    def validate(self):
        for field in (
            "max_claim_period_days",
            "max_days_after_trip",
            "evidence_date_window_days",
            "approver_ageing_days",
            "exception_ageing_days",
        ):
            if cint(self.get(field)) < 0:
                frappe.throw(_("{0} cannot be negative.").format(self.meta.get_label(field)))
        for field in (
            "high_distance_km_threshold",
            "high_value_line_threshold",
            "high_claim_total_threshold",
            "mandatory_evidence_threshold",
            "evidence_amount_tolerance",
            "max_attachment_size_mb",
        ):
            if flt(self.get(field)) < 0:
                frappe.throw(_("{0} cannot be negative.").format(self.meta.get_label(field)))
        self.allowed_file_extensions = ",".join(
            e.strip().lower().lstrip(".") for e in (self.allowed_file_extensions or "").split(",") if e.strip()
        )
