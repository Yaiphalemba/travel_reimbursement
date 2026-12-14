"""Effective-dated mileage rate engine.

BR-001/002/009, FR-002/003: rates are *records* in Travel Rate Master. The
controller never contains a rate literal. The rate that was applied is copied
onto the claim line, so later master changes can't touch history.
"""
import frappe
from frappe.utils import flt, getdate

from travel_reimbursement.constants import MILEAGE_MODES

FAR_FUTURE = "9999-12-31"


def specificity(row, company=None, department=None):
    """4-level precedence: dept+company > dept > company > global."""
    dept_match = bool(row.get("department")) and row.get("department") == department
    comp_match = bool(row.get("company")) and row.get("company") == company
    return (2 if dept_match else 0) + (1 if comp_match else 0)


def pick_best(rows, company=None, department=None):
    """Pure function: choose the most specific, then most recently effective row."""
    if not rows:
        return None
    return max(
        rows,
        key=lambda r: (specificity(r, company, department), str(getdate(r.get("effective_from")))),
    )


def get_effective_rate(travel_mode, trip_date, company=None, department=None):
    """Rate master row effective on `trip_date` for the mode, or None.

    Steps (Tech doc section 5): identify mode -> find rate effective on trip
    date -> prefer company/department specific -> else global.
    """
    if travel_mode not in MILEAGE_MODES or not trip_date:
        return None
    rows = frappe.db.sql(
        """
        select name, rate, company, department, effective_from, effective_to
        from `tabTravel Rate Master`
        where enabled = 1
          and travel_mode = %(mode)s
          and effective_from <= %(d)s
          and (effective_to is null or effective_to >= %(d)s)
          and ifnull(company, '') in ('', %(company)s)
          and ifnull(department, '') in ('', %(department)s)
        """,
        {
            "mode": travel_mode,
            "d": getdate(trip_date),
            "company": company or "",
            "department": department or "",
        },
        as_dict=True,
    )
    return pick_best(rows, company, department)


def mileage_amount(km, rate, precision=2):
    return flt(flt(km) * flt(rate), precision)


def rate_has_been_used(rate_name):
    return bool(frappe.db.exists("Travel Claim Line", {"rate_master": rate_name}))


def last_used_trip_date(rate_name):
    return frappe.db.sql(
        "select max(trip_date) from `tabTravel Claim Line` where rate_master = %s", rate_name
    )[0][0]
