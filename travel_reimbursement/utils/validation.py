"""Claim / line calculation and policy validation (Tech doc sections 5, 9, 12)."""
import frappe
from frappe import _
from frappe.utils import cint, date_diff, flt, getdate, today
from frappe.utils import escape_html

from travel_reimbursement.constants import (
    COMMUTE_EXC_DT,
    FARE_MODES,
    MILEAGE_MODES,
)
from travel_reimbursement.utils.evidence_validation import validate_line_evidence
from travel_reimbursement.utils.rate_engine import get_effective_rate, mileage_amount


def throw_errors(errors, title=None):
    if not errors:
        return
    msg = "<ul>" + "".join(f"<li>{e}</li>" for e in errors) + "</ul>"
    frappe.throw(msg, title=title or _("Policy validation failed"))


def _row(line):
    return _("Row {0}").format(line.idx)


# --------------------------------------------------------------------------
# Calculation (runs while the claim is in an employee-editable state only)
# --------------------------------------------------------------------------
def calculate_line(line, claim):
    """Derive rate and amount. Never trusts client-supplied rate/amount."""
    precision = line.precision("amount") if hasattr(line, "precision") else 2
    mode = line.travel_mode

    if mode in MILEAGE_MODES:
        line.actual_fare = 0
        line.no_formal_bill = 0
        line.self_declaration = 0
        rate_row = (
            get_effective_rate(mode, line.trip_date, claim.get("company"), claim.get("department"))
            if line.trip_date
            else None
        )
        line.applicable_rate = flt(rate_row.rate) if rate_row else 0
        line.rate_master = rate_row.name if rate_row else None
        line.amount = mileage_amount(line.official_km, line.applicable_rate, precision)
    else:
        # Actual-fare modes: never apply a mileage rate.
        line.official_km = 0
        line.applicable_rate = 0
        line.rate_master = None
        line.amount = flt(line.actual_fare, precision)

    # Employees never set sanctioned amounts; reviewers lower it later.
    line.sanctioned_amount = line.amount
    if not line.evidence_verification_status:
        line.evidence_verification_status = "Pending"


# --------------------------------------------------------------------------
# Header validation
# --------------------------------------------------------------------------
def validate_claim_period(claim, settings):
    lines = claim.get("lines") or []
    dates = [getdate(l.trip_date) for l in lines if l.trip_date]
    if not claim.from_date:
        claim.from_date = min(dates) if dates else getdate(today())
    if not claim.to_date:
        claim.to_date = max(dates) if dates else getdate(today())
    if getdate(claim.from_date) > getdate(claim.to_date):
        frappe.throw(_("Claim period: From Date cannot be after To Date."))
    max_days = cint(settings.max_claim_period_days)
    if max_days and date_diff(claim.to_date, claim.from_date) + 1 > max_days:
        frappe.throw(_("A claim can cover at most {0} days. Split the trips into separate claims.").format(max_days))


# --------------------------------------------------------------------------
# Submission-time validation (collects every problem, then throws once)
# --------------------------------------------------------------------------
def is_home_to_office(line, settings):
    if cint(line.is_home_office_commute):
        return True
    home = _keywords(settings.home_keywords)
    office = _keywords(settings.office_keywords)
    if not home or not office:
        return False
    o, d = (line.origin or "").lower(), (line.destination or "").lower()
    has = lambda text, kws: any(k in text for k in kws)  # noqa: E731
    return (has(o, home) and has(d, office)) or (has(o, office) and has(d, home))


def _keywords(text):
    return [k.strip().lower() for k in (text or "").split(",") if k.strip()]


def has_commute_exception(employee, trip_date):
    if not employee or not trip_date:
        return None
    return frappe.db.get_value(
        COMMUTE_EXC_DT,
        {
            "employee": employee,
            "enabled": 1,
            "valid_from": ["<=", getdate(trip_date)],
            "valid_to": [">=", getdate(trip_date)],
        },
        "name",
    )


def validate_for_submission(claim, settings):
    errors = []

    lines = claim.get("lines") or []
    if not lines:
        errors.append(_("Add at least one trip or expense line."))
    if not cint(claim.declaration_accepted):
        errors.append(_("Please accept the employee declaration."))
    if not claim.manager_approver:
        errors.append(
            _("No approver found. Set Expense Approver / Reports To on the Employee, or a default approver in Travel Policy Settings.")
        )
    if cint(settings.require_cost_center) and not claim.cost_center:
        if any(not l.cost_center for l in lines):
            errors.append(_("Cost Centre is required (on the claim or on each line)."))

    for line in lines:
        errors.extend(_validate_line(line, claim, settings))

    throw_errors(errors, _("Cannot submit claim"))


def _validate_line(line, claim, settings):
    errs = []
    r = _row(line)
    mode = line.travel_mode

    if not mode:
        return [f"{r}: " + _("Travel Mode is required.")]
    if not line.trip_date:
        errs.append(f"{r}: " + _("Trip Date is required."))
    else:
        td = getdate(line.trip_date)
        if claim.from_date and claim.to_date and not (getdate(claim.from_date) <= td <= getdate(claim.to_date)):
            errs.append(f"{r}: " + _("Trip Date must fall within the claim period."))
        if td > getdate(today()) and not cint(settings.allow_future_trip_dates):
            errs.append(f"{r}: " + _("Trip Date cannot be in the future."))
        max_age = cint(settings.max_days_after_trip)
        if max_age and date_diff(today(), td) > max_age:
            errs.append(f"{r}: " + _("Claims must be submitted within {0} days of the trip.").format(max_age))

    for fieldname, label in (("origin", _("Origin")), ("destination", _("Destination")), ("business_purpose", _("Business Purpose"))):
        if not (line.get(fieldname) or "").strip():
            errs.append(f"{r}: " + _("{0} is required.").format(label))

    if mode in MILEAGE_MODES:
        if flt(line.official_km) <= 0:
            errs.append(f"{r}: " + _("Official KM must be greater than zero for {0}.").format(mode))
        if not line.rate_master or flt(line.applicable_rate) <= 0:
            errs.append(f"{r}: " + _("No applicable {0} rate found for {1}. Ask Policy Admin to add a Travel Rate Master record.").format(mode, line.trip_date))
    elif mode in FARE_MODES:
        if flt(line.actual_fare) <= 0:
            errs.append(f"{r}: " + _("Actual Fare must be greater than zero for {0}.").format(mode))

    errs.extend(f"{r}: {e}" for e in validate_line_evidence(line, settings))

    if cint(settings.block_home_to_office_commute) and is_home_to_office(line, settings):
        exc = has_commute_exception(claim.employee, line.trip_date)
        if exc:
            line.commute_exception = exc
        else:
            errs.append(
                f"{r}: " + _("Home-to-office commuting is not reimbursable unless an approved Travel Commute Exception covers {0}.").format(escape_html(str(line.trip_date)))
            )
    return errs


# --------------------------------------------------------------------------
# Totals
# --------------------------------------------------------------------------
def compute_totals(claim):
    lines = claim.get("lines") or []
    mileage = [l for l in lines if l.travel_mode in MILEAGE_MODES]
    fare = [l for l in lines if l.travel_mode not in MILEAGE_MODES]
    claim.total_km = flt(sum(flt(l.official_km) for l in mileage), 2)
    claim.total_mileage_amount = flt(sum(flt(l.amount) for l in mileage), 2)
    claim.total_fare_amount = flt(sum(flt(l.amount) for l in fare), 2)
    claim.total_claimed_amount = flt(sum(flt(l.amount) for l in lines), 2)
    claim.total_sanctioned_amount = flt(sum(flt(l.sanctioned_amount) for l in lines), 2)
