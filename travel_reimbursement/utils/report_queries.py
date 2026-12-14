"""Query layer shared by the script reports. All raw SQL is scoped with
claim_scope_sql so non-privileged users only ever see their own / routed claims."""
import json
from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import date_diff, flt, getdate, now_datetime, today

from travel_reimbursement.constants import (
    CLAIM_DT,
    EVIDENCE_RULES,
    EXCEPTION_DT,
    FINANCE_APPROVED,
    MANAGER_APPROVED,
    MILEAGE_MODES,
    PROCESSED,
    REJECTED,
    RETURNED,
    SUBMITTED,
)
from travel_reimbursement.permissions import claim_scope_sql
from travel_reimbursement.utils import has_full_access


def col(fieldname, label, fieldtype="Data", width=120, options=None):
    c = {"fieldname": fieldname, "label": _(label), "fieldtype": fieldtype, "width": width}
    if options:
        c["options"] = options
    return c


def _line_where(f, values):
    c = ["p.docstatus < 2", "l.parentfield = 'lines'"]
    values["mileage_modes"] = tuple(MILEAGE_MODES)
    simple = {
        "company": "p.company = %(company)s",
        "employee": "p.employee = %(employee)s",
        "department": "p.department = %(department)s",
        "travel_mode": "l.travel_mode = %(travel_mode)s",
        "workflow_state": "p.workflow_state = %(workflow_state)s",
        "from_date": "l.trip_date >= %(from_date)s",
        "to_date": "l.trip_date <= %(to_date)s",
        "cost_center": "coalesce(nullif(l.cost_center, ''), p.cost_center) = %(cost_center)s",
        "project": "coalesce(nullif(l.project, ''), p.project) = %(project)s",
        "customer": "coalesce(nullif(l.customer, ''), p.customer) = %(customer)s",
    }
    for key, sql in simple.items():
        if f.get(key):
            c.append(sql)
            values[key] = f[key]
    if f.get("mode_group") == "Mileage":
        c.append("l.travel_mode in %(mileage_modes)s")
    elif f.get("mode_group") == "Actual Fare":
        c.append("l.travel_mode not in %(mileage_modes)s")
    if f.get("no_formal_bill"):
        c.append("l.no_formal_bill = 1")
    scope = claim_scope_sql("p")
    if scope:
        c.append(scope)
    return " and ".join(c)


def line_rows(f, extra_where=""):
    values = {}
    where = _line_where(f, values)
    if extra_where:
        where += " and " + extra_where
    return frappe.db.sql(
        f"""
        select p.name claim, p.employee, p.employee_name, p.department, p.company, p.workflow_state,
               p.posting_date, p.manager_approver, p.expense_claim, p.payment_reference,
               l.trip_date, l.travel_mode, l.origin, l.destination, l.business_purpose,
               l.official_km, l.applicable_rate, l.actual_fare, l.amount, l.sanctioned_amount,
               l.no_formal_bill, l.self_declaration, l.evidence_type, l.evidence_attachment,
               l.evidence_amount, l.transaction_reference, l.transaction_date,
               l.evidence_verification_status,
               coalesce(nullif(l.cost_center, ''), p.cost_center) cost_center,
               coalesce(nullif(l.project, ''), p.project) project,
               coalesce(nullif(l.customer, ''), p.customer) customer
        from `tabTravel Claim Line` l
        inner join `tab{CLAIM_DT}` p on p.name = l.parent
        where {where}
        order by l.trip_date desc, p.name, l.idx
        """,
        values,
        as_dict=True,
    )


def _summary(rows):
    return [
        {"label": _("Total Claimed"), "value": sum(flt(r.get("claimed", r.get("amount"))) for r in rows), "datatype": "Currency"},
        {"label": _("Total Sanctioned"), "value": sum(flt(r.get("sanctioned", r.get("sanctioned_amount"))) for r in rows), "datatype": "Currency"},
    ]


# ---------------------------------------------------------------- 1. Register
def register(f):
    cols = [
        col("claim", "Claim", "Link", 140, CLAIM_DT), col("workflow_state", "Status", "Data", 110),
        col("employee_name", "Employee", "Data", 150), col("department", "Department", "Link", 130, "Department"),
        col("trip_date", "Trip Date", "Date", 95), col("travel_mode", "Mode", "Data", 90),
        col("origin", "Origin", "Data", 120), col("destination", "Destination", "Data", 120),
        col("business_purpose", "Purpose", "Data", 180), col("official_km", "KM", "Float", 70),
        col("applicable_rate", "Rate/KM", "Currency", 80), col("actual_fare", "Actual Fare", "Currency", 95),
        col("amount", "Claimed", "Currency", 100), col("sanctioned_amount", "Sanctioned", "Currency", 100),
        col("no_formal_bill", "No Bill", "Check", 70), col("evidence_type", "Evidence", "Data", 80),
        col("cost_center", "Cost Centre", "Link", 130, "Cost Center"), col("project", "Project", "Link", 110, "Project"),
    ]
    rows = line_rows(f)
    return cols, rows, None, None, _summary(rows)


# ---------------------------------------------------------------- group helpers
def _aggregate(rows, keyfn):
    out = OrderedDict()
    for r in rows:
        k = keyfn(r) or _("(none)")
        g = out.setdefault(k, dict(group=k, claims=set(), lines=0, km=0.0, mileage=0.0, fare=0.0, claimed=0.0, sanctioned=0.0))
        g["claims"].add(r.claim)
        g["lines"] += 1
        g["claimed"] += flt(r.amount)
        g["sanctioned"] += flt(r.sanctioned_amount)
        if r.travel_mode in MILEAGE_MODES:
            g["km"] += flt(r.official_km)
            g["mileage"] += flt(r.amount)
        else:
            g["fare"] += flt(r.amount)
    data = []
    for g in out.values():
        g["claims"] = len(g["claims"])
        data.append(g)
    return data


def _group_cols(label):
    return [
        col("group", label, "Data", 200), col("claims", "Claims", "Int", 70), col("lines", "Lines", "Int", 70),
        col("km", "Mileage KM", "Float", 100), col("mileage", "Mileage Amount", "Currency", 120),
        col("fare", "Actual-Fare Amount", "Currency", 130), col("claimed", "Claimed", "Currency", 110),
        col("sanctioned", "Sanctioned", "Currency", 110),
    ]


def _chart(data, value="sanctioned", label="Sanctioned"):
    top = sorted(data, key=lambda d: d[value], reverse=True)[:12]
    if not top:
        return None
    return {"data": {"labels": [d["group"] for d in top], "datasets": [{"name": _(label), "values": [flt(d[value], 2) for d in top]}]}, "type": "bar"}


# ---------------------------------------------------------------- 2. Mode-wise
def mode_wise(f):
    data = _aggregate(line_rows(f), lambda r: r.travel_mode)
    return _group_cols("Travel Mode"), data, None, _chart(data), _summary(data)


# ---------------------------------------------------------------- 3. Employee / Department / Month
def employee_department(f):
    by = f.get("group_by") or "Employee"
    keyfn = {
        "Employee": lambda r: f"{r.employee_name} ({r.employee})",
        "Department": lambda r: r.department,
        "Month": lambda r: getdate(r.trip_date).strftime("%Y-%m"),
    }[by]
    data = _aggregate(line_rows(f), keyfn)
    if by == "Month":
        data.sort(key=lambda d: d["group"])
    return _group_cols(by), data, None, _chart(data), _summary(data)


# ---------------------------------------------------------------- 4. Project / Customer / Cost centre
def project_customer(f):
    by = f.get("group_by") or "Project"
    attr = {"Project": "project", "Customer": "customer", "Cost Center": "cost_center"}[by]
    data = _aggregate(line_rows(f), lambda r: r.get(attr))
    return _group_cols(by), data, None, _chart(data), _summary(data)


# ---------------------------------------------------------------- 5. Pending approvals
def pending_approvals(f):
    c = ["p.docstatus = 0", "p.workflow_state in (%(s1)s, %(s2)s)"]
    values = {"s1": SUBMITTED, "s2": MANAGER_APPROVED}
    if f.get("company"):
        c.append("p.company = %(company)s"); values["company"] = f["company"]
    if f.get("department"):
        c.append("p.department = %(department)s"); values["department"] = f["department"]
    if f.get("manager_approver"):
        c.append("p.manager_approver = %(manager_approver)s"); values["manager_approver"] = f["manager_approver"]
    scope = claim_scope_sql("p")
    if scope:
        c.append(scope)
    rows = frappe.db.sql(
        f"""select p.name claim, p.employee_name, p.department, p.workflow_state, p.manager_approver,
                   p.total_claimed_amount, p.open_exception_count, coalesce(p.last_action_on, p.modified) since
            from `tab{CLAIM_DT}` p where {' and '.join(c)} order by since asc""",
        values, as_dict=True,
    )
    now = now_datetime()
    for r in rows:
        r["pending_with"] = _("Manager") if r.workflow_state == SUBMITTED else _("Finance")
        r["pending_days"] = date_diff(now, r.since)
    cols = [
        col("claim", "Claim", "Link", 140, CLAIM_DT), col("employee_name", "Employee", "Data", 150),
        col("department", "Department", "Link", 130, "Department"), col("workflow_state", "Status", "Data", 120),
        col("pending_with", "Pending With", "Data", 100), col("manager_approver", "Manager", "Link", 160, "User"),
        col("total_claimed_amount", "Total Claimed", "Currency", 110), col("open_exception_count", "Open Exceptions", "Int", 110),
        col("since", "Pending Since", "Datetime", 150), col("pending_days", "Days", "Int", 60),
    ]
    return cols, rows


# ---------------------------------------------------------------- 6. Rejected / returned
def rejected_returned(f):
    c = ["p.docstatus < 2", "(p.workflow_state in (%(s1)s, %(s2)s) or ifnull(p.corrected_from, '') != '' or ifnull(p.return_reason, '') != '')"]
    values = {"s1": REJECTED, "s2": RETURNED}
    for key, sql in (("company", "p.company = %(company)s"), ("employee", "p.employee = %(employee)s"),
                     ("from_date", "p.posting_date >= %(from_date)s"), ("to_date", "p.posting_date <= %(to_date)s")):
        if f.get(key):
            c.append(sql); values[key] = f[key]
    scope = claim_scope_sql("p")
    if scope:
        c.append(scope)
    rows = frappe.db.sql(
        f"""select p.name claim, p.employee_name, p.department, p.workflow_state, p.posting_date,
                   p.total_claimed_amount, p.return_reason, p.rejection_reason, p.corrected_from, p.modified
            from `tab{CLAIM_DT}` p where {' and '.join(c)} order by p.modified desc""",
        values, as_dict=True,
    )
    cols = [
        col("claim", "Claim", "Link", 140, CLAIM_DT), col("employee_name", "Employee", "Data", 150),
        col("department", "Department", "Link", 120, "Department"), col("workflow_state", "Status", "Data", 100),
        col("posting_date", "Posting Date", "Date", 95), col("total_claimed_amount", "Total Claimed", "Currency", 110),
        col("return_reason", "Return Reason", "Data", 240), col("rejection_reason", "Rejection Reason", "Data", 240),
        col("corrected_from", "Corrected From", "Link", 140, CLAIM_DT),
    ]
    return cols, rows


# ---------------------------------------------------------------- 7. No formal bill
def no_formal_bill(f):
    f = dict(f, no_formal_bill=1)
    rows = line_rows(f)
    for r in rows:
        if r.evidence_attachment:
            r["evidence_status"] = _("Attached")
        elif r.self_declaration:
            r["evidence_status"] = _("Self-declared (no evidence)")
        else:
            r["evidence_status"] = _("Missing")
    cols = [
        col("claim", "Claim", "Link", 140, CLAIM_DT), col("workflow_state", "Status", "Data", 110),
        col("employee_name", "Employee", "Data", 150), col("trip_date", "Trip Date", "Date", 95),
        col("travel_mode", "Mode", "Data", 90), col("origin", "Origin", "Data", 120), col("destination", "Destination", "Data", 120),
        col("amount", "Claimed", "Currency", 100), col("evidence_status", "Evidence Status", "Data", 160),
        col("evidence_type", "Evidence Type", "Data", 100), col("evidence_amount", "Evidence Amount", "Currency", 110),
        col("transaction_reference", "Txn Ref", "Data", 130), col("transaction_date", "Txn Date", "Date", 95),
        col("evidence_verification_status", "Verification", "Data", 100),
    ]
    return cols, rows, None, None, _summary(rows)


# ---------------------------------------------------------------- 8. Evidence exceptions
def evidence_exceptions(f):
    filters = {"rule": ["in", list(EVIDENCE_RULES)]}
    if f.get("rule"):
        filters["rule"] = f["rule"]
    for key in ("status", "severity", "employee"):
        if f.get(key):
            filters[key] = f[key]
    if f.get("from_date"):
        filters["creation"] = [">=", f["from_date"]]
    rows = frappe.get_list(
        EXCEPTION_DT,
        filters=filters,
        fields=["name", "claim", "employee_name", "rule", "severity", "status", "details", "reviewer", "resolved_on", "creation"],
        order_by="creation desc",
        limit_page_length=2000,
    )
    cols = [
        col("name", "Exception", "Link", 140, EXCEPTION_DT), col("claim", "Claim", "Link", 140, CLAIM_DT),
        col("employee_name", "Employee", "Data", 150), col("rule", "Rule", "Data", 220),
        col("severity", "Severity", "Data", 80), col("status", "Status", "Data", 100),
        col("details", "Details", "Data", 300), col("reviewer", "Reviewer", "Link", 140, "User"),
        col("resolved_on", "Resolved On", "Datetime", 140), col("creation", "Raised On", "Datetime", 140),
    ]
    return cols, rows


# ---------------------------------------------------------------- 9. Rate history
def rate_history(f):
    filters = {}
    if f.get("travel_mode"):
        filters["travel_mode"] = f["travel_mode"]
    rows = frappe.get_all(
        "Travel Rate Master", filters=filters,
        fields=["name", "travel_mode", "rate", "company", "department", "effective_from", "effective_to", "enabled", "remarks"],
        order_by="travel_mode asc, effective_from desc",
    )
    usage = {r.rate_master: r.n for r in frappe.db.sql(
        "select rate_master, count(*) n from `tabTravel Claim Line` where ifnull(rate_master, '') != '' group by rate_master", as_dict=True)}
    t = getdate(today())
    for r in rows:
        if not r.enabled:
            r["status"] = _("Disabled")
        elif getdate(r.effective_from) > t:
            r["status"] = _("Future")
        elif r.effective_to and getdate(r.effective_to) < t:
            r["status"] = _("Expired")
        else:
            r["status"] = _("Active")
        r["claim_lines"] = usage.get(r.name, 0)
    cols = [
        col("name", "Rate Record", "Link", 150, "Travel Rate Master"), col("travel_mode", "Mode", "Data", 100),
        col("rate", "Rate per KM", "Currency", 100), col("status", "Status", "Data", 90),
        col("effective_from", "From", "Date", 95), col("effective_to", "To", "Date", 95),
        col("company", "Company", "Link", 130, "Company"), col("department", "Department", "Link", 130, "Department"),
        col("claim_lines", "Claim Lines Using", "Int", 120), col("remarks", "Remarks", "Data", 220),
    ]
    return cols, rows


# ---------------------------------------------------------------- 10. Monthly finance export
def monthly_finance_export(f):
    values = {"mileage_modes": tuple(MILEAGE_MODES), "s1": FINANCE_APPROVED, "s2": PROCESSED}
    c = ["p.docstatus = 1", "p.workflow_state in (%(s1)s, %(s2)s)", "l.parentfield = 'lines'"]
    for key, sql in (("company", "p.company = %(company)s"), ("department", "p.department = %(department)s"),
                     ("from_date", "p.posting_date >= %(from_date)s"), ("to_date", "p.posting_date <= %(to_date)s"),
                     ("workflow_state", "p.workflow_state = %(workflow_state)s")):
        if f.get(key):
            c.append(sql); values[key] = f[key]
    scope = claim_scope_sql("p")
    if scope:
        c.append(scope)
    rows = frappe.db.sql(
        f"""select p.name claim, p.posting_date, p.employee, p.employee_name, p.department, p.cost_center, p.project,
                   p.workflow_state, p.expense_claim, p.payment_reference, p.payment_date,
                   sum(case when l.travel_mode in %(mileage_modes)s then l.official_km else 0 end) total_km,
                   sum(case when l.travel_mode in %(mileage_modes)s then l.sanctioned_amount else 0 end) mileage_amount,
                   sum(case when l.travel_mode not in %(mileage_modes)s then l.sanctioned_amount else 0 end) fare_amount,
                   sum(l.amount) claimed, sum(l.sanctioned_amount) sanctioned
            from `tab{CLAIM_DT}` p inner join `tabTravel Claim Line` l on l.parent = p.name
            where {' and '.join(c)} group by p.name order by p.posting_date, p.name""",
        values, as_dict=True,
    )
    cols = [
        col("claim", "Claim", "Link", 140, CLAIM_DT), col("posting_date", "Posting Date", "Date", 95),
        col("employee", "Employee", "Link", 110, "Employee"), col("employee_name", "Employee Name", "Data", 150),
        col("department", "Department", "Link", 120, "Department"), col("cost_center", "Cost Centre", "Link", 130, "Cost Center"),
        col("project", "Project", "Link", 110, "Project"), col("total_km", "Mileage KM", "Float", 90),
        col("mileage_amount", "Mileage Sanctioned", "Currency", 120), col("fare_amount", "Actual-Fare Sanctioned", "Currency", 130),
        col("claimed", "Claimed", "Currency", 100), col("sanctioned", "Sanctioned", "Currency", 100),
        col("workflow_state", "Status", "Data", 100), col("expense_claim", "Expense Claim", "Data", 130),
        col("payment_reference", "Payment Ref", "Data", 130), col("payment_date", "Payment Date", "Date", 95),
    ]
    return cols, rows, None, None, _summary(rows)


# ---------------------------------------------------------------- 11. Audit trail
def audit_trail(f):
    if not has_full_access():
        frappe.throw(_("Not permitted."), frappe.PermissionError)
    filters = {}
    if f.get("claim"):
        filters["docname"] = f["claim"]
    versions = frappe.get_all(
        "Version", filters=dict(filters, ref_doctype=CLAIM_DT),
        fields=["name", "docname", "owner", "creation", "data"], order_by="creation desc", limit_page_length=1000,
    )
    out = []
    for v in versions:
        if f.get("from_date") and getdate(v.creation) < getdate(f["from_date"]):
            continue
        if f.get("to_date") and getdate(v.creation) > getdate(f["to_date"]):
            continue
        try:
            d = json.loads(v.data or "{}")
        except ValueError:
            d = {}
        parts = [f"{c[0]}: {c[1]} -> {c[2]}" for c in d.get("changed", []) if c and c[0] not in ("modified", "modified_by")]
        for rc in d.get("row_changed", []):
            parts.append(f"{rc[0]} row {rc[1]}: " + ", ".join(f"{x[0]}: {x[1]} -> {x[2]}" for x in rc[3]))
        parts += [f"{a[0]}: row added" for a in d.get("added", [])] + [f"{a[0]}: row removed" for a in d.get("removed", [])]
        if parts:
            out.append(dict(claim=v.docname, changed_by=v.owner, changed_on=v.creation, changes="; ".join(parts)[:1000]))
    cols = [col("changed_on", "When", "Datetime", 150), col("claim", "Claim", "Link", 140, CLAIM_DT),
            col("changed_by", "By", "Link", 170, "User"), col("changes", "Changes", "Data", 700)]
    return cols, out
