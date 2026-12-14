"""Shared constants for the Travel Reimbursement app.

Nothing monetary lives here on purpose: the 15/km and 7/km rates are *data*
(Travel Rate Master), never code. See utils/rate_engine.py.
"""

CLAIM_DT = "Travel Reimbursement Claim"
LINE_DT = "Travel Claim Line"
RATE_DT = "Travel Rate Master"
SETTINGS_DT = "Travel Policy Settings"
EXCEPTION_DT = "Travel Claim Exception"
COMMUTE_EXC_DT = "Travel Commute Exception"

ROLE_EMPLOYEE = "Travel Employee"
ROLE_APPROVER = "Travel Approver"
ROLE_FINANCE = "Travel Finance"
ROLE_ADMIN = "Travel Policy Admin"
ROLE_AUDITOR = "Travel Auditor"
ROLES = (ROLE_EMPLOYEE, ROLE_APPROVER, ROLE_FINANCE, ROLE_ADMIN, ROLE_AUDITOR)

# Roles that can see every claim (read scope). Write power is decided by DocPerm + workflow.
FULL_ACCESS_ROLES = frozenset({"System Manager", ROLE_ADMIN, ROLE_FINANCE, ROLE_AUDITOR})
# Roles that may create a claim on behalf of another employee.
ON_BEHALF_ROLES = frozenset({"System Manager", ROLE_ADMIN})

# ---- Workflow ---------------------------------------------------------------
WORKFLOW_NAME = "Travel Reimbursement Claim Approval"

DRAFT = "Draft"
SUBMITTED = "Submitted"
MANAGER_APPROVED = "Manager Approved"
FINANCE_APPROVED = "Finance Approved"
PROCESSED = "Processed"
RETURNED = "Returned"
REJECTED = "Rejected"
CANCELLED = "Cancelled"

EDITABLE_STATES = (DRAFT, RETURNED)  # employee owns the content in these states
REVIEW_STATES = (SUBMITTED, MANAGER_APPROVED)

# ---- Travel modes -----------------------------------------------------------
MILEAGE_MODES = ("Car", "Two-Wheeler")
FARE_MODES = ("Metro", "Rail", "Bus", "Auto", "E-rickshaw", "Taxi", "Toll", "Parking", "Other")
ALL_MODES = MILEAGE_MODES + FARE_MODES

# ---- Exceptions -------------------------------------------------------------
OPEN_EXCEPTION_STATUSES = ("Open", "Under Review")

RULE_DUPLICATE = "Duplicate Claim"
RULE_HIGH_DISTANCE = "High Distance"
RULE_HIGH_VALUE = "High Value Line"
RULE_HIGH_TOTAL = "High Claim Total"
RULE_SELF_DECLARATION = "Missing Evidence - Self Declaration"
RULE_AMOUNT_MISMATCH = "Evidence Amount Mismatch"
RULE_DATE_WINDOW = "Evidence Date Outside Window"
RULE_EVIDENCE_UNCLEAR = "Evidence Unclear"
RULE_OTHER = "Other"

EVIDENCE_RULES = (RULE_SELF_DECLARATION, RULE_AMOUNT_MISMATCH, RULE_DATE_WINDOW, RULE_EVIDENCE_UNCLEAR)

# ---- Review lock ------------------------------------------------------------
# While a claim is under review the employee's content is frozen. Reviewers may
# only touch these fields (header / line) in the matching state.
HEADER_REVIEW_FIELDS = {
    SUBMITTED: {"manager_remarks", "return_reason", "rejection_reason"},
    MANAGER_APPROVED: {
        "finance_remarks", "return_reason", "rejection_reason",
        "cost_center", "project", "customer",
    },
}
LINE_REVIEW_FIELDS = {
    SUBMITTED: set(),
    MANAGER_APPROVED: {
        "sanctioned_amount", "evidence_verification_status",
        "cost_center", "project", "customer",
    },
}
# Fields never compared when diffing rows / headers.
IGNORED_FIELDS = {
    "modified", "modified_by", "creation", "owner", "idx", "docstatus", "parent",
    "parentfield", "parenttype", "name", "workflow_state", "last_action_on",
    "total_sanctioned_amount", "open_exception_count", "doctype",
}
