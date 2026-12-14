"""Scheduled jobs (Tech doc 17). They only read, notify and *add* exception
records - they never rewrite historical transactions."""
import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, flt, getdate, now_datetime, today

from travel_reimbursement.constants import (
    CANCELLED,
    CLAIM_DT,
    EXCEPTION_DT,
    MANAGER_APPROVED,
    MILEAGE_MODES,
    OPEN_EXCEPTION_STATUSES,
    REJECTED,
    ROLE_ADMIN,
    RULE_DUPLICATE,
    SUBMITTED,
)
from travel_reimbursement.utils import finance_users, get_settings, users_with_role
from travel_reimbursement.utils.notifications import notify_users
from travel_reimbursement.utils.rate_engine import get_effective_rate


def _safe(fn):
    try:
        fn()
    except Exception:
        frappe.log_error(title=f"Travel Reimbursement job failed: {fn.__name__}")


def daily():
    for fn in (notify_ageing_approvals, remind_unresolved_exceptions, flag_rate_gaps):
        _safe(fn)


def weekly():
    _safe(detect_duplicate_patterns)


def monthly():
    _safe(send_monthly_summary)


# ---------------------------------------------------------------------------
def notify_ageing_approvals():
    days = cint(get_settings().approver_ageing_days)
    if days <= 0:
        return
    cutoff = add_to_date(now_datetime(), days=-days)
    rows = frappe.db.sql(
        f"""
        select name, workflow_state, manager_approver, employee_name, total_claimed_amount
        from `tab{CLAIM_DT}`
        where docstatus = 0 and workflow_state in (%s, %s)
          and coalesce(last_action_on, modified) < %s
        """,
        (SUBMITTED, MANAGER_APPROVED, cutoff),
        as_dict=True,
    )
    fin = finance_users()
    for r in rows:
        subject = _("Reminder: travel claim {0} ({1}) has been pending for {2}+ day(s)").format(
            r.name, r.employee_name, days
        )
        targets = [r.manager_approver] if r.workflow_state == SUBMITTED else fin
        notify_users(targets, subject, _("Total claimed: {0}").format(r.total_claimed_amount), CLAIM_DT, r.name)


def remind_unresolved_exceptions():
    days = cint(get_settings().exception_ageing_days)
    if days <= 0:
        return
    cutoff = add_to_date(now_datetime(), days=-days)
    rows = frappe.get_all(
        EXCEPTION_DT,
        filters={"status": ["in", list(OPEN_EXCEPTION_STATUSES)], "creation": ["<", cutoff]},
        fields=["name", "claim", "rule", "severity"],
        order_by="creation asc",
        limit=200,
    )
    if not rows:
        return
    body = "<br>".join(f"{r.claim}: {r.rule} ({r.severity})" for r in rows[:25])
    notify_users(
        finance_users(),
        _("{0} travel exception(s) unresolved for {1}+ day(s)").format(len(rows), days),
        body,
        EXCEPTION_DT,
        rows[0].name,
    )


def flag_rate_gaps():
    """Notify Policy Admins when a mileage mode has no active rate, or a rate ends within 7 days."""
    admins = users_with_role(ROLE_ADMIN)
    for mode in MILEAGE_MODES:
        if not get_effective_rate(mode, today()):
            notify_users(
                admins,
                _("No active {0} rate").format(mode),
                _("Travel Rate Master has no enabled global rate effective today for {0}. Claims cannot be submitted until one exists.").format(mode),
            )
    expiring = frappe.get_all(
        "Travel Rate Master",
        filters={"enabled": 1, "effective_to": ["between", [today(), add_days(today(), 7)]]},
        fields=["name", "travel_mode", "effective_to"],
    )
    for r in expiring:
        notify_users(
            admins,
            _("Travel rate {0} ({1}) ends on {2}").format(r.name, r.travel_mode, r.effective_to),
            _("Add the successor rate record before this one expires."),
            "Travel Rate Master",
            r.name,
        )


def detect_duplicate_patterns():
    """Cross-claim duplicates that slipped through (e.g. two drafts saved before either was submitted)."""
    since = add_days(today(), -60)
    groups = frappe.db.sql(
        f"""
        select p.employee, l.trip_date, l.travel_mode, lower(trim(l.origin)) origin,
               lower(trim(l.destination)) destination, group_concat(distinct p.name order by p.creation) claims
        from `tabTravel Claim Line` l
        inner join `tab{CLAIM_DT}` p on p.name = l.parent
        where p.docstatus < 2 and ifnull(p.workflow_state, '') not in (%s, %s)
          and l.trip_date >= %s and ifnull(l.origin, '') != '' and ifnull(l.destination, '') != ''
        group by p.employee, l.trip_date, l.travel_mode, lower(trim(l.origin)), lower(trim(l.destination)),
                 round(l.amount, 2)
        having count(distinct p.name) > 1
        """,
        (REJECTED, CANCELLED, since),
        as_dict=True,
    )
    for g in groups:
        claims = (g.claims or "").split(",")
        for later in claims[1:]:
            key = f"{later}|{RULE_DUPLICATE}|pattern"
            if frappe.db.exists(EXCEPTION_DT, {"dedup_key": key}):
                continue
            employee = frappe.db.get_value(CLAIM_DT, later, ["employee", "employee_name", "employee_user"], as_dict=True)
            frappe.get_doc(
                {
                    "doctype": EXCEPTION_DT,
                    "claim": later,
                    "employee": employee.employee,
                    "employee_name": employee.employee_name,
                    "employee_user": employee.employee_user,
                    "rule": RULE_DUPLICATE,
                    "severity": "High",
                    "details": _("Same employee/date/mode/route/amount also appears in {0}.").format(claims[0]),
                    "status": "Open",
                    "source": "Scheduled Job",
                    "dedup_key": key,
                }
            ).insert(ignore_permissions=True)


def send_monthly_summary():
    if not cint(get_settings().send_monthly_summary):
        return
    first_this = getdate(today()).replace(day=1)
    last_prev = add_days(first_this, -1)
    first_prev = last_prev.replace(day=1)
    rows = frappe.db.sql(
        f"""
        select l.travel_mode, count(*) lines, sum(l.official_km) km, sum(l.sanctioned_amount) amount
        from `tabTravel Claim Line` l inner join `tab{CLAIM_DT}` p on p.name = l.parent
        where p.docstatus = 1 and p.posting_date between %s and %s
        group by l.travel_mode order by amount desc
        """,
        (first_prev, last_prev),
        as_dict=True,
    )
    if not rows:
        return
    body = "<br>".join(
        f"{r.travel_mode}: {r.lines} line(s), {flt(r.km, 1)} km, {flt(r.amount, 2)}" for r in rows
    )
    notify_users(
        finance_users(),
        _("Travel reimbursement summary {0} to {1}").format(first_prev, last_prev),
        body,
    )
