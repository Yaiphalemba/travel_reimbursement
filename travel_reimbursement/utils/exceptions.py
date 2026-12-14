"""Exception engine: evaluates soft policy flags and mirrors them into
Travel Claim Exception records (FR-010, FR-011, Policy section 9)."""
import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from travel_reimbursement.constants import (
    EXCEPTION_DT,
    MILEAGE_MODES,
    OPEN_EXCEPTION_STATUSES,
    RULE_DUPLICATE,
    RULE_HIGH_DISTANCE,
    RULE_HIGH_TOTAL,
    RULE_HIGH_VALUE,
)
from travel_reimbursement.utils.duplicate_detection import find_duplicates
from travel_reimbursement.utils.evidence_validation import evidence_flags


def evaluate_claim(claim, settings):
    """Return a list of {rule, severity, details, idx, line_name} for the claim."""
    out = []
    for line in claim.get("lines") or []:
        found = list(evidence_flags(line, settings))

        km_limit = flt(settings.high_distance_km_threshold)
        if km_limit and line.travel_mode in MILEAGE_MODES and flt(line.official_km) >= km_limit:
            found.append(
                dict(
                    rule=RULE_HIGH_DISTANCE,
                    severity="Medium",
                    details=_("{0} km is at or above the {1} km review threshold.").format(line.official_km, km_limit),
                )
            )

        value_limit = flt(settings.high_value_line_threshold)
        if value_limit and flt(line.amount) >= value_limit:
            found.append(
                dict(
                    rule=RULE_HIGH_VALUE,
                    severity="Medium",
                    details=_("Line amount {0} is at or above the {1} review threshold.").format(
                        flt(line.amount, 2), value_limit
                    ),
                )
            )

        if cint(settings.duplicate_check_enabled):
            dups = find_duplicates(claim, line)
            if dups:
                found.append(
                    dict(
                        rule=RULE_DUPLICATE,
                        severity="High",
                        details=_("Possible duplicate of: {0}.").format(", ".join(dups)),
                    )
                )

        for f in found:
            f.update(idx=cint(line.idx), line_name=line.get("name"))
            out.append(f)

    total_limit = flt(settings.high_claim_total_threshold)
    if total_limit and flt(claim.total_claimed_amount) >= total_limit:
        out.append(
            dict(
                rule=RULE_HIGH_TOTAL,
                severity="Medium",
                details=_("Claim total {0} is at or above the {1} review threshold.").format(
                    flt(claim.total_claimed_amount, 2), total_limit
                ),
                idx=0,
                line_name=None,
            )
        )
    return out


def dedup_key(claim_name, ex):
    return f"{claim_name}|{ex['rule']}|{ex['idx']}"


def blocking_exceptions(claim, settings):
    """High-severity flags that are still unresolved (used to gate Finance approval)."""
    if not cint(settings.block_finance_approval_on_high_severity):
        return []
    blocking = []
    for ex in evaluate_claim(claim, settings):
        if ex["severity"] != "High":
            continue
        status = frappe.db.get_value(EXCEPTION_DT, {"dedup_key": dedup_key(claim.name, ex)}, "status")
        if status in ("Resolved", "Waived"):
            continue
        blocking.append(ex)
    return blocking


def sync_exceptions(claim, settings):
    """Create / reopen / auto-clear validation-sourced exceptions, then refresh the count."""
    current = {dedup_key(claim.name, ex): ex for ex in evaluate_claim(claim, settings)}
    existing = {
        e.dedup_key: e
        for e in frappe.get_all(
            EXCEPTION_DT,
            filters={"claim": claim.name, "source": "Validation"},
            fields=["name", "dedup_key", "status"],
        )
    }

    for key, ex in current.items():
        row = existing.get(key)
        if not row:
            frappe.get_doc(
                {
                    "doctype": EXCEPTION_DT,
                    "claim": claim.name,
                    "employee": claim.employee,
                    "employee_name": claim.employee_name,
                    "employee_user": claim.employee_user,
                    "claim_line": ex.get("line_name"),
                    "row_idx": ex["idx"],
                    "rule": ex["rule"],
                    "severity": ex["severity"],
                    "details": ex["details"],
                    "status": "Open",
                    "source": "Validation",
                    "dedup_key": key,
                }
            ).insert(ignore_permissions=True)
        elif row.status == "Auto-Cleared":
            frappe.db.set_value(EXCEPTION_DT, row.name, {"status": "Open", "details": ex["details"]})

    for key, row in existing.items():
        if key not in current and row.status in OPEN_EXCEPTION_STATUSES:
            frappe.db.set_value(
                EXCEPTION_DT,
                row.name,
                {"status": "Auto-Cleared", "resolution": _("Condition no longer applies after the claim was edited."), "resolved_on": now_datetime()},
            )

    refresh_open_count(claim.name)


def refresh_open_count(claim_name):
    count = frappe.db.count(
        EXCEPTION_DT, {"claim": claim_name, "status": ["in", list(OPEN_EXCEPTION_STATUSES)]}
    )
    frappe.db.set_value("Travel Reimbursement Claim", claim_name, "open_exception_count", count, update_modified=False)
    return count
