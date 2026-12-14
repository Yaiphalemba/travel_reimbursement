"""Duplicate detection: employee + date + mode + origin + destination + (amount | km)."""
import frappe
from frappe.utils import cint, flt

from travel_reimbursement.constants import CANCELLED, CLAIM_DT, REJECTED


def _norm(s):
    return " ".join((s or "").lower().split())


def _key(line):
    return (
        str(line.trip_date),
        line.travel_mode,
        _norm(line.origin),
        _norm(line.destination),
    )


def _same_quantity(a, b):
    if flt(a.amount) and flt(a.amount) == flt(b.amount):
        return True
    return flt(a.official_km) > 0 and flt(a.official_km) == flt(b.official_km)


def find_duplicates(claim, line):
    """Return human-readable descriptions of other lines that look like `line`."""
    out = []
    if not (line.trip_date and line.travel_mode):
        return out

    # 1) inside the same claim (flag only the later row)
    for other in claim.get("lines") or []:
        if other is line or cint(other.idx) >= cint(line.idx):
            continue
        if _key(other) == _key(line) and _same_quantity(other, line):
            out.append(f"row {other.idx} of this claim")

    # 2) other live claims of the same employee
    rows = frappe.db.sql(
        f"""
        select l.parent, l.idx
        from `tabTravel Claim Line` l
        inner join `tab{CLAIM_DT}` p on p.name = l.parent
        where p.employee = %(employee)s
          and p.docstatus < 2
          and p.name != %(claim)s
          and ifnull(p.workflow_state, '') not in (%(rejected)s, %(cancelled)s)
          and l.trip_date = %(trip_date)s
          and l.travel_mode = %(mode)s
          and lower(trim(l.origin)) = %(origin)s
          and lower(trim(l.destination)) = %(destination)s
          and (l.amount = %(amount)s or (%(km)s > 0 and l.official_km = %(km)s))
        limit 5
        """,
        {
            "employee": claim.employee,
            "claim": claim.name or "",
            "rejected": REJECTED,
            "cancelled": CANCELLED,
            "trip_date": line.trip_date,
            "mode": line.travel_mode,
            "origin": _norm(line.origin),
            "destination": _norm(line.destination),
            "amount": flt(line.amount),
            "km": flt(line.official_km),
        },
        as_dict=True,
    )
    out.extend(f"{r.parent} (row {r.idx})" for r in rows)
    return out
