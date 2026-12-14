"""Evidence rules (Policy section 6-7, Tech doc sections 6-7).

No OCR dependency on purpose (Tech doc 7): amount/date are *entered* by the
employee and compared against the claim.
"""
import os

import frappe
from frappe import _
from frappe.utils import cint, date_diff, escape_html, flt

from travel_reimbursement.constants import (
    CLAIM_DT,
    MILEAGE_MODES,
    RULE_AMOUNT_MISMATCH,
    RULE_DATE_WINDOW,
    RULE_EVIDENCE_UNCLEAR,
    RULE_SELF_DECLARATION,
)


def file_ext(path):
    return os.path.splitext((path or "").split("?")[0])[1].lstrip(".").lower()


def allowed_extensions(settings):
    return {
        e.strip().lower().lstrip(".")
        for e in (settings.allowed_file_extensions or "").split(",")
        if e.strip()
    }


def evidence_required_reason(line, settings):
    """Why evidence is mandatory for this line ('' if it is not)."""
    if line.travel_mode in MILEAGE_MODES:
        return ""
    if cint(line.no_formal_bill) and cint(settings.require_evidence_for_no_formal_bill):
        return _("No Formal Bill")
    if line.travel_mode in ("Toll", "Parking") and cint(settings.require_evidence_for_toll_parking):
        return _("Toll / Parking")
    if cint(settings.require_evidence_for_actual_fare):
        return _("Actual-fare claim")
    threshold = flt(settings.mandatory_evidence_threshold)
    if threshold and flt(line.amount) >= threshold:
        return _("amount at or above {0}").format(threshold)
    return ""


def validate_line_evidence(line, settings):
    """Hard-blocking checks; returns a list of error strings (no row prefix)."""
    errs = []
    has_file = bool((line.evidence_attachment or "").strip())
    reason = evidence_required_reason(line, settings)

    if cint(line.self_declaration) and not (
        cint(line.no_formal_bill) and cint(settings.allow_self_declaration_without_evidence)
    ):
        errs.append(_("Self-declaration is not permitted by policy settings."))

    if reason and not has_file:
        self_declared = (
            cint(line.no_formal_bill)
            and cint(settings.allow_self_declaration_without_evidence)
            and cint(line.self_declaration)
        )
        if not self_declared:
            errs.append(_("Payment/receipt evidence is required ({0}).").format(reason))

    if has_file:
        ext = file_ext(line.evidence_attachment)
        allowed = allowed_extensions(settings)
        if allowed and ext not in allowed:
            errs.append(
                _("Evidence file type '.{0}' is not allowed. Allowed: {1}.").format(
                    escape_html(ext), ", ".join(sorted(allowed))
                )
            )
        if (line.evidence_attachment or "").startswith("/files/"):
            errs.append(_("Evidence must be a private file. Re-upload it as private."))
        if cint(settings.require_evidence_amount) and not flt(line.evidence_amount):
            errs.append(_("Enter the amount shown on the evidence."))
    return errs


def evidence_flags(line, settings):
    """Soft flags (become Travel Claim Exception records). Returns list of dicts."""
    flags = []
    has_file = bool((line.evidence_attachment or "").strip())

    if cint(line.no_formal_bill) and cint(line.self_declaration) and not has_file:
        flags.append(
            dict(
                rule=RULE_SELF_DECLARATION,
                severity="High",
                details=_("No digital evidence attached; employee self-declaration needs Finance/HR review."),
            )
        )

    if has_file and flt(line.evidence_amount):
        tolerance = flt(settings.evidence_amount_tolerance)
        if abs(flt(line.evidence_amount) - flt(line.amount)) > tolerance:
            flags.append(
                dict(
                    rule=RULE_AMOUNT_MISMATCH,
                    severity="Medium",
                    details=_("Evidence shows {0} but the claimed amount is {1}.").format(
                        flt(line.evidence_amount, 2), flt(line.amount, 2)
                    ),
                )
            )

    if has_file and line.transaction_date and line.trip_date:
        window = settings.evidence_date_window_days
        window = 1 if window in (None, "") else cint(window)
        if abs(date_diff(line.transaction_date, line.trip_date)) > window:
            flags.append(
                dict(
                    rule=RULE_DATE_WINDOW,
                    severity="Medium",
                    details=_("Evidence dated {0} is outside {1} day(s) of trip date {2}.").format(
                        line.transaction_date, window, line.trip_date
                    ),
                )
            )

    if line.evidence_verification_status in ("Unclear", "Rejected"):
        flags.append(
            dict(
                rule=RULE_EVIDENCE_UNCLEAR,
                severity="High",
                details=_("Finance marked the evidence as {0}.").format(line.evidence_verification_status),
            )
        )
    return flags


# --------------------------------------------------------------------------
# File hook: attachments on a claim are always private, typed and size-capped
# --------------------------------------------------------------------------
def validate_evidence_file(doc, method=None):
    if doc.attached_to_doctype != CLAIM_DT:
        return
    from travel_reimbursement.utils import get_settings

    settings = get_settings()
    if not cint(doc.is_private):
        doc.is_private = 1

    allowed = allowed_extensions(settings)
    ext = file_ext(doc.file_name or doc.file_url)
    if allowed and ext and ext not in allowed:
        frappe.throw(
            _("File type '.{0}' is not allowed for travel evidence. Allowed: {1}.").format(
                escape_html(ext), ", ".join(sorted(allowed))
            )
        )

    max_mb = flt(settings.max_attachment_size_mb)
    size = cint(doc.get("file_size")) or (len(doc.content) if doc.get("content") else 0)
    if max_mb and size > max_mb * 1024 * 1024:
        frappe.throw(_("Evidence file is larger than the allowed {0} MB.").format(max_mb))


def secure_and_link_files(claim):
    """Make every line's evidence private and bound to *this* claim.

    - public file  -> flipped to private (Frappe moves it on disk)
    - unattached   -> attached to this claim
    - attached to another claim -> cloned *only* if the user can read that claim
      (stops someone linking a colleague's screenshot by guessing a URL)
    """
    for line in claim.get("lines") or []:
        url = (line.evidence_attachment or "").strip()
        if not url:
            continue
        name = frappe.db.get_value("File", {"file_url": url}, "name")
        if not name:
            continue
        f = frappe.get_doc("File", name)
        if f.attached_to_doctype and f.attached_to_doctype != CLAIM_DT:
            frappe.throw(_("Row {0}: this file belongs to another document and cannot be used as evidence.").format(line.idx))

        if f.attached_to_doctype == CLAIM_DT and f.attached_to_name and f.attached_to_name != claim.name:
            if str(f.attached_to_name).startswith("new-"):
                pass
            elif not frappe.has_permission(CLAIM_DT, "read", doc=f.attached_to_name):
                frappe.throw(_("Row {0}: you do not have access to this evidence file.").format(line.idx))
            else:
                frappe.get_doc(
                    {
                        "doctype": "File",
                        "file_name": f.file_name,
                        "file_url": f.file_url,
                        "is_private": 1,
                        "attached_to_doctype": CLAIM_DT,
                        "attached_to_name": claim.name,
                        "attached_to_field": "evidence_attachment",
                    }
                ).insert(ignore_permissions=True)
                continue
        elif not f.attached_to_doctype and f.owner != frappe.session.user:
            from travel_reimbursement.utils import has_full_access

            if not has_full_access():
                frappe.throw(_("Row {0}: you do not have access to this evidence file.").format(line.idx))

        changed = False
        if not cint(f.is_private):
            f.is_private = 1
            changed = True
        if f.attached_to_doctype != CLAIM_DT or f.attached_to_name != claim.name:
            f.attached_to_doctype = CLAIM_DT
            f.attached_to_name = claim.name
            f.attached_to_field = "evidence_attachment"
            changed = True
        if changed:
            f.save(ignore_permissions=True)
            if f.file_url != url and line.name:
                frappe.db.set_value(
                    "Travel Claim Line", line.name, "evidence_attachment", f.file_url, update_modified=False
                )
