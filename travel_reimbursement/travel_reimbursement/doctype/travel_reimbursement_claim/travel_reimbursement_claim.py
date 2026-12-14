import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate, now_datetime

from travel_reimbursement.constants import (
    CANCELLED,
    CLAIM_DT,
    DRAFT,
    EDITABLE_STATES,
    EXCEPTION_DT,
    FINANCE_APPROVED,
    HEADER_REVIEW_FIELDS,
    IGNORED_FIELDS,
    LINE_REVIEW_FIELDS,
    MANAGER_APPROVED,
    PROCESSED,
    REJECTED,
    RETURNED,
    REVIEW_STATES,
    SUBMITTED,
)
from travel_reimbursement.utils import (
    can_act_on_behalf,
    employee_has_field,
    get_settings,
    user_roles,
)
from travel_reimbursement.utils.evidence_validation import secure_and_link_files
from travel_reimbursement.utils.exceptions import blocking_exceptions, sync_exceptions
from travel_reimbursement.utils.notifications import notify_users
from travel_reimbursement.utils.validation import (
    calculate_line,
    compute_totals,
    validate_claim_period,
    validate_for_submission,
)


class TravelReimbursementClaim(Document):
    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def before_validate(self):
        self.set_employee_details()
        self.resolve_manager_approver()

    def validate(self):
        settings = get_settings()
        old_state, new_state = self.old_state, self.state

        self.check_creator_scope()

        # Decide by the state we are *leaving*: a submit action flips docstatus before
        # validate runs, so docstatus alone would skip the lock on the approval save.
        if old_state is None or old_state in EDITABLE_STATES:
            # Employee owns the content: (re)calculate everything from policy.
            validate_claim_period(self, settings)
            for line in self.lines:
                calculate_line(line, self)
            if new_state == SUBMITTED:
                validate_for_submission(self, settings)
            compute_totals(self)
        elif old_state in REVIEW_STATES:
            # Under review: content is frozen, reviewers touch whitelisted fields only.
            self.enforce_review_lock(old_state)
            self.validate_sanctioned_amounts()
            compute_totals(self)
        # Approved / Processed / terminal states: nothing is recalculated, ever (BR-009).

        self.validate_state_transition(old_state, new_state, settings)

    def on_update(self):
        self.record_state_change()
        if self.docstatus == 0:
            secure_and_link_files(self)
            sync_exceptions(self, get_settings())

    def on_update_after_submit(self):
        self.record_state_change()

    def on_cancel(self):
        self.record_state_change()

    def on_submit(self):
        # Finance Approved: freeze. Rates were stamped on each line at calculation time
        # and are never recalculated after this point (BR-009).
        self.db_set("last_action_on", now_datetime(), update_modified=False)

    def before_cancel(self):
        if self.expense_claim and frappe.db.exists("Expense Claim", self.expense_claim):
            if frappe.db.get_value("Expense Claim", self.expense_claim, "docstatus") == 1:
                frappe.throw(
                    _("Expense Claim {0} is already submitted. Cancel it first, then cancel this claim.").format(
                        self.expense_claim
                    )
                )

    def on_trash(self):
        if (self.workflow_state or DRAFT) != DRAFT and "System Manager" not in user_roles():
            frappe.throw(_("Only Draft claims can be deleted. Use Cancel/Reject so the audit trail is kept."))
        # Draft-only housekeeping: auto-generated exceptions would otherwise block deletion (link check).
        frappe.db.delete(EXCEPTION_DT, {"claim": self.name})

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------
    @property
    def old_state(self):
        before = self.get_doc_before_save()
        return (before.get("workflow_state") or DRAFT) if before else None

    @property
    def state(self):
        return self.workflow_state or DRAFT

    # ------------------------------------------------------------------
    # Header
    # ------------------------------------------------------------------
    def set_employee_details(self):
        if not self.employee:
            return
        emp = frappe.db.get_value(
            "Employee",
            self.employee,
            ["employee_name", "department", "company", "user_id"],
            as_dict=True,
        )
        if not emp:
            return
        if self.old_state is None or self.old_state in EDITABLE_STATES:
            self.employee_name = emp.employee_name
            self.department = emp.department
            self.company = emp.company
            self.employee_user = emp.user_id
            if not self.cost_center and employee_has_field("payroll_cost_center"):
                self.cost_center = frappe.db.get_value("Employee", self.employee, "payroll_cost_center")

    def resolve_manager_approver(self):
        """Expense Approver -> Reports To -> default in settings. Never the claimant."""
        if not (self.old_state is None or self.old_state in EDITABLE_STATES):
            return
        candidate = None
        if employee_has_field("expense_approver"):
            candidate = frappe.db.get_value("Employee", self.employee, "expense_approver")
        if not candidate:
            reports_to = frappe.db.get_value("Employee", self.employee, "reports_to")
            if reports_to:
                candidate = frappe.db.get_value("Employee", reports_to, "user_id")
        if not candidate or candidate == self.employee_user:
            candidate = get_settings().default_manager_approver
        if candidate == self.employee_user:
            candidate = None
        self.manager_approver = candidate

    def check_creator_scope(self):
        if not self.is_new():
            return
        if can_act_on_behalf():
            return
        my_user = frappe.session.user
        if not self.employee_user or self.employee_user != my_user:
            frappe.throw(_("You can only create travel claims for your own Employee record."))

    # ------------------------------------------------------------------
    # Review lock
    # ------------------------------------------------------------------
    def enforce_review_lock(self, old_state):
        before = self.get_doc_before_save()
        if not before:
            return
        allowed_header = HEADER_REVIEW_FIELDS.get(old_state, set())
        allowed_line = LINE_REVIEW_FIELDS.get(old_state, set())
        problems = []

        header_fields = [
            df.fieldname
            for df in self.meta.fields
            if df.fieldtype not in ("Section Break", "Column Break", "Tab Break", "HTML", "Table", "Button")
        ]
        for fieldname in header_fields:
            if fieldname in IGNORED_FIELDS or fieldname in allowed_header:
                continue
            if _differs(before.get(fieldname), self.get(fieldname)):
                problems.append(self.meta.get_label(fieldname))

        if len(before.lines) != len(self.lines):
            problems.append(_("number of trip lines"))
        else:
            line_meta = frappe.get_meta("Travel Claim Line")
            line_fields = [
                df.fieldname
                for df in line_meta.fields
                if df.fieldtype not in ("Section Break", "Column Break", "Tab Break", "HTML", "Button")
            ]
            old_by_name = {l.name: l for l in before.lines}
            for line in self.lines:
                old = old_by_name.get(line.name)
                if not old:
                    problems.append(_("new trip line"))
                    continue
                for fieldname in line_fields:
                    if fieldname in IGNORED_FIELDS or fieldname in allowed_line:
                        continue
                    if _differs(old.get(fieldname), line.get(fieldname)):
                        problems.append(_("Row {0}: {1}").format(line.idx, line_meta.get_label(fieldname)))

        if problems:
            frappe.throw(
                _("This claim is under review and its content is locked. Changed: {0}. Use 'Return for Correction' to let the employee edit.").format(
                    ", ".join(sorted(set(str(p) for p in problems)))
                ),
                title=_("Claim locked"),
            )

    def validate_sanctioned_amounts(self):
        for line in self.lines:
            sanctioned, claimed = flt(line.sanctioned_amount), flt(line.amount)
            if sanctioned < 0 or sanctioned > claimed:
                frappe.throw(
                    _("Row {0}: Sanctioned Amount must be between 0 and the claimed amount ({1}).").format(
                        line.idx, claimed
                    )
                )

    # ------------------------------------------------------------------
    # Workflow rules (segregation of duties, reasons, gating)
    # ------------------------------------------------------------------
    def validate_state_transition(self, old_state, new_state, settings):
        if old_state == new_state:
            return
        user = frappe.session.user

        if new_state in (MANAGER_APPROVED, FINANCE_APPROVED) and self.employee_user and user == self.employee_user:
            frappe.throw(_("You cannot approve your own travel claim."), title=_("Segregation of duties"))

        if old_state == SUBMITTED and new_state in (MANAGER_APPROVED, RETURNED, REJECTED):
            if user != "Administrator" and user != self.manager_approver and not (
                {"System Manager"} & user_roles(user)
            ):
                frappe.throw(
                    _("Only the assigned approver ({0}) can act on this claim at the manager stage.").format(
                        self.manager_approver
                    )
                )

        if new_state == RETURNED and not (self.return_reason or "").strip():
            frappe.throw(_("A reason is required when returning a claim for correction."))
        if new_state == REJECTED and not (self.rejection_reason or "").strip():
            frappe.throw(_("A reason is required when rejecting a claim."))

        if new_state == FINANCE_APPROVED:
            blockers = blocking_exceptions(self, settings)
            if blockers:
                frappe.throw(
                    _("Resolve or waive these High-severity exceptions before Finance approval:<br>{0}").format(
                        "<br>".join(f"• Row {b['idx']}: {b['rule']} - {b['details']}" for b in blockers)
                    ),
                    title=_("Open exceptions"),
                )
            if flt(self.total_sanctioned_amount) < flt(self.total_claimed_amount) and not (
                self.finance_remarks or ""
            ).strip():
                frappe.throw(_("Finance Remarks are required when the sanctioned amount is lower than the claimed amount."))
            if flt(self.total_sanctioned_amount) <= 0:
                frappe.throw(_("Total sanctioned amount must be greater than zero to approve. Reject the claim instead."))

        if new_state == PROCESSED and not ((self.payment_reference or "").strip() or self.expense_claim):
            frappe.throw(_("Enter a Payment Reference or create the Expense Claim before marking the claim Processed."))

    # ------------------------------------------------------------------
    # Audit + notifications
    # ------------------------------------------------------------------
    def record_state_change(self):
        before = self.get_doc_before_save()
        old = (before.get("workflow_state") or DRAFT) if before else None
        new = self.state
        if old == new and before:
            return

        self.db_set("last_action_on", now_datetime(), update_modified=False)
        if new == PROCESSED:
            self.db_set("processed_on", now_datetime(), update_modified=False)

        reason = {
            RETURNED: self.return_reason,
            REJECTED: self.rejection_reason,
            FINANCE_APPROVED: self.finance_remarks,
            MANAGER_APPROVED: self.manager_remarks,
        }.get(new)
        text = _("{0} moved the claim from {1} to {2}.").format(frappe.session.user, old or "-", new)
        if reason:
            text += " " + _("Reason/remarks: {0}").format(frappe.utils.escape_html(reason))
        if before:
            self.add_comment("Info", text)

        settings = get_settings()
        if cint(settings.notify_employee_on_status_change) and new in (
            RETURNED,
            REJECTED,
            FINANCE_APPROVED,
            PROCESSED,
            CANCELLED,
        ):
            notify_users(
                [self.employee_user],
                _("Travel claim {0} is now {1}").format(self.name, new),
                text,
                CLAIM_DT,
                self.name,
            )
        if new == SUBMITTED and self.manager_approver:
            notify_users(
                [self.manager_approver],
                _("Travel claim {0} from {1} awaits your approval").format(self.name, self.employee_name),
                _("Total claimed: {0}").format(self.total_claimed_amount),
                CLAIM_DT,
                self.name,
            )


def _differs(a, b):
    """Type-tolerant comparison (dates vs strings, floats, None vs '')."""
    if a in (None, "") and b in (None, ""):
        return False
    try:
        if isinstance(a, (int, float)) or isinstance(b, (int, float)):
            return flt(a) != flt(b)
    except Exception:
        pass
    if hasattr(a, "isoformat") or hasattr(b, "isoformat"):
        try:
            return getdate(a) != getdate(b)
        except Exception:
            pass
    return str(a) != str(b)
