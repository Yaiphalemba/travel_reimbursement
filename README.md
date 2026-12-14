# Travel Reimbursement for Frappe / ERPNext

A Frappe app for **local travel and conveyance reimbursement**: employees claim mileage (own car or two-wheeler) and actual fares (metro, rail, bus, auto, e-rickshaw, taxi, toll, parking); managers and Finance approve; accounts reimburse through standard ERPNext/HRMS documents.

Built from three source documents: the *Travel and Local Conveyance Reimbursement Policy*, the *Business Requirements Document*, and the *Technical Implementation and SRS*. Everything lives in this separate app. No core Frappe or ERPNext files are modified.

> **End-user documentation:** a non-technical, field-by-field *User Guide* is delivered separately. This README is for administrators and developers.

---

## Contents

1. [Features](#features)
2. [Requirements](#requirements)
3. [Installation](#installation)
4. [First-time setup](#first-time-setup)
5. [Roles and permissions](#roles-and-permissions)
6. [Claim workflow](#claim-workflow)
7. [DocTypes](#doctypes)
8. [Business rules](#business-rules)
9. [Accounting integration (HRMS)](#accounting-integration-hrms)
10. [Reports](#reports)
11. [Scheduled jobs](#scheduled-jobs)
12. [Whitelisted API](#whitelisted-api)
13. [Hooks and extension points](#hooks-and-extension-points)
14. [Project structure](#project-structure)
15. [Development and testing](#development-and-testing)
16. [Upgrade and uninstall](#upgrade-and-uninstall)
17. [Troubleshooting](#troubleshooting)
18. [Design decisions and limitations](#design-decisions-and-limitations)
19. [License](#license)

---

## Features

| Area | What it does |
|---|---|
| **Rate engine** | Per-km rates are *data* (`Travel Rate Master`), never code. Effective-dated, with company/department overrides and a global fallback. The applied rate is copied onto each claim line, so later rate changes never touch history. |
| **Claim lines** | One claim, many trip lines. Mileage modes (Car, Two-Wheeler) use `km x rate`. Fare modes use the actual fare. |
| **Evidence** | "No Formal Bill" lines, payment screenshots (Paytm/UPI/bank/app), transaction reference, date and amount. File type and size limits. Evidence files are forced private. |
| **Policy validation** | Collects every problem and shows them in one message. Route, purpose, claim period, trip age, future dates, evidence, home-to-office commute. |
| **Exceptions** | Soft flags (duplicates, amount mismatch, evidence date window, high distance/value/total, self-declaration) logged as `Travel Claim Exception` records. High-severity items block Finance approval. |
| **Workflow** | Draft, Submitted, Manager Approved, Finance Approved, Processed, plus Returned, Rejected, Cancelled. Mandatory reasons. Segregation of duties. Review lock. |
| **Accounting** | Creates an HRMS Expense Claim and Payment Entry from an approved claim. Payment Reference and Payment Date are filled automatically from real payments. |
| **Reports** | 11 script reports covering registers, summaries, pending approvals, evidence exceptions, rate history, finance export and audit trail. |
| **Automation** | Scheduled reminders, rate-gap alerts, duplicate-pattern detection, optional monthly summary. |
| **Security** | Row-level scoping: employees see their own claims, managers see claims routed to them, Finance/HR/Auditors see all. Evidence files inherit that scope. |

---

## Requirements

| Component | Version |
|---|---|
| Frappe Framework | 15.x (declared range 15 to 16) |
| ERPNext | 15.x (declared range 15 to 16), **required** |
| HRMS | Optional. Needed only for Expense Claim / Payment Entry integration |
| Python | 3.10+ |

Dependencies are declared in `pyproject.toml` under `[tool.bench.frappe-dependencies]` and `required_apps` in `hooks.py`.

---

## Installation

```bash
cd ~/frappe-bench

# from a local folder or a git URL
bench get-app /path/to/travel_reimbursement
# bench get-app https://github.com/<you>/travel_reimbursement

bench --site <site-name> install-app travel_reimbursement
bench --site <site-name> migrate
bench build --app travel_reimbursement
bench restart            # production only
```

### What installation creates

| Item | Detail |
|---|---|
| **Roles** | `Travel Employee`, `Travel Approver`, `Travel Finance`, `Travel Policy Admin`, `Travel Auditor` |
| **Workflow** | `Travel Reimbursement Claim Approval` with all states, actions and transitions (created once, never overwritten by later migrations) |
| **Workflow States / Actions** | The eight states and seven action names |
| **Seed rates** | Car **15/km** and Two-Wheeler **7/km**, effective **1 January of the install year**. Edit in *Travel Rate Master* to match your policy start date |
| **Settings** | `Travel Policy Settings` with sensible defaults and a travel-mode to Expense Claim Type mapping |
| **Expense Claim Types** | `Travel - Mileage`, `Travel - Public Transport`, `Travel - Toll and Parking` (only if HRMS is installed) |
| **Workspace** | A *Travel Reimbursement* workspace with shortcuts and links to all reports |

`before_install` creates the roles, `after_install` does the rest, and `after_migrate` re-runs the idempotent parts (roles, workflow masters, workflow if missing, Expense Claim Types).

---

## First-time setup

1. **Assign roles.** Give users the roles in the table below. To give `Travel Employee` to every active employee that has a user:
   ```bash
   bench --site <site-name> execute travel_reimbursement.install.assign_employee_role
   ```
   Employees also need the standard `Employee` role so the Employee link resolves.
2. **Approver routing.** For each employee, set **Expense Approver** (HRMS) or **Reports To**, or set a **Default Manager Approver** in *Travel Policy Settings*. The approver user must hold `Travel Approver`; submission is blocked otherwise.
3. **Review rates** in *Travel Rate Master*.
4. **Review** *Travel Policy Settings* (evidence rules, thresholds, allowed files, commute keywords, notification timings, expense-type mapping).
5. **Accounting.** On each Expense Claim Type created by the app, add the default expense account per company.
6. **Run one test claim** from Draft to Processed.

---

## Roles and permissions

| Role | Intended users | Claims | Other |
|---|---|---|---|
| **Travel Employee** | All claimants | Create/edit own claims (while Draft or Returned); read-only afterwards | Read rates and own exceptions |
| **Travel Approver** | Managers | Read and act on claims routed to them after submission | Read exceptions on those claims |
| **Travel Finance** | Accounts | Read all; edit review fields; approve, return, reject, mark processed; submit permission | Resolve exceptions, create Expense Claim/Payment Entry, finance reports |
| **Travel Policy Admin** | HR | Read all; create claims on behalf; cancel approved claims | Manage rates, settings, commute exceptions |
| **Travel Auditor** | Audit | Read-only, all claims | All reports incl. audit trail |
| **System Manager** | Admins | Full | Full |

**Row-level scoping** (`permissions.py`): non-privileged users see a claim only if they are the claimant (`employee_user`), the owner, or the assigned `manager_approver` once the claim has left Draft. The same rule applies to exceptions. Private evidence files follow the permission of the claim they are attached to.

**Field-level permissions:** `Sanctioned Amount` and `Evidence Verification` on claim lines are permission level 1 (Finance, Policy Admin, System Manager can write).

---

## Claim workflow

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Submitted: Submit (Employee)
    Returned --> Submitted: Resubmit (Employee)
    Submitted --> ManagerApproved: Approve (Approver)
    Submitted --> Returned: Return for Correction
    Submitted --> Rejected: Reject
    ManagerApproved --> FinanceApproved: Approve (Finance)
    ManagerApproved --> Returned: Return for Correction
    ManagerApproved --> Rejected: Reject
    FinanceApproved --> Processed: Mark Processed (Finance)
    FinanceApproved --> Cancelled: Cancel (Policy Admin)
    Processed --> Cancelled: Cancel (Policy Admin)
```

| State | `docstatus` | Editable by |
|---|---|---|
| Draft | 0 | Travel Employee |
| Submitted | 0 | Travel Approver (remarks and decision only) |
| Manager Approved | 0 | Travel Finance (review fields only) |
| **Finance Approved** | **1** | Frozen. Processing fields only |
| Processed | 1 | Frozen |
| Returned | 0 | Travel Employee |
| Rejected | 0 | Terminal |
| Cancelled | 2 | Terminal |

Notes:
- **Finance Approved is the submit point.** The document becomes submitted (`docstatus = 1`) and is immutable thereafter.
- **Review lock.** While Submitted or Manager Approved, the employee's content is frozen. Reviewers may only change whitelisted fields (constants `HEADER_REVIEW_FIELDS` / `LINE_REVIEW_FIELDS`). The lock keys off the *previous* workflow state, because a submit action flips `docstatus` before `validate` runs.
- **Segregation of duties.** Nobody can approve their own claim, and only the assigned approver can act at the manager stage.
- **Mandatory reasons** for Return and Reject. The form prompts for them, saves them, then runs the workflow action (Frappe's `apply_workflow` reloads the document from the database and ignores unsaved client edits).
- **Rejected is terminal.** Use **Create Corrected Claim** (copies to a new Draft with `corrected_from` set). Returned claims are simply edited and resubmitted.

---

## DocTypes

| DocType | Type | Purpose |
|---|---|---|
| **Travel Reimbursement Claim** | Submittable | The claim header, totals, review and processing fields. Naming `TRC-.YYYY.-.#####`. Tracks changes |
| **Travel Claim Line** | Child | One trip or expense: mode, date, route, purpose, km, fare, applied rate, amounts, evidence, allocation |
| **Travel Rate Master** | Master | Effective-dated per-km rate by mode, optionally scoped to company/department. Naming `TRM-<mode>-####` |
| **Travel Policy Settings** | Single | All configurable policy: periods, evidence, thresholds, commute keywords, notifications, mapping |
| **Travel Expense Mapping** | Child of Settings | Travel mode to Expense Claim Type name |
| **Travel Claim Exception** | Log | A flagged issue on a claim, with severity, status and resolution. Naming `TCE-.YYYY.-.#####` |
| **Travel Commute Exception** | Master | HR-approved permission for an employee to claim home-to-office travel over a date range. Naming `TCX-.YYYY.-.####` |

`Travel Commute Exception` is an addition to the source Tech document. It gives the "blocked unless an approved exception exists" rule (BR-008) an explicit approval record. It is a *permission granted in advance*, whereas `Travel Claim Exception` is a *problem flagged afterwards*.

### Evidence is stored on the line
One attachment per line, with type, amount, transaction reference and transaction date. There is no separate evidence DocType, matching the field specification in the Tech document.

---

## Business rules

### Rate calculation (`utils/rate_engine.py`)
1. Mileage modes only (Car, Two-Wheeler).
2. Find enabled rate records for the mode with `effective_from <= trip_date` and `effective_to` empty or `>= trip_date`, scoped to the claim's company/department or global.
3. Precedence: **department + company > department > company > global**, then latest `effective_from`.
4. `amount = flt(km * rate, precision)`. The rate and rate record are stamped on the line.
5. Fare modes never use a mileage rate; the amount is the actual fare.
6. Claims are recalculated **only** while Draft or Returned. Approved claims are never recalculated.

### Rate Master integrity
- Overlapping enabled records for the same mode and scope are rejected.
- A rate already used by any claim line can only be **ended** (set `effective_to`); rate, mode, start date and scope are locked, it cannot be disabled or deleted.

### Submission validation (`utils/validation.py`)
All problems are collected and shown together. Checks include: at least one line, declaration accepted, approver resolved, per-row mode/date/origin/destination/purpose, trip date within the claim period, not in the future, not older than the configured age, `km > 0` for mileage, a rate exists, `fare > 0` for fare modes, evidence rules, home-to-office commute rule, optional cost-centre requirement.

### Evidence (`utils/evidence_validation.py`)
Evidence is mandatory for: No Formal Bill (configurable), Toll/Parking (configurable), optionally all fares, and any fare at or above a threshold. Self-declaration is permitted only if enabled and is always logged as a High exception. Files are limited by extension and size and are forced private; a File hook enforces this on upload, and the claim controller secures and links files after save (a file already attached to another claim is cloned only if the user can read that claim).

### Exceptions (`utils/exceptions.py`)
Re-evaluated on every Draft/Returned save and reconciled against existing records with a `dedup_key`: new ones are created, reappearing ones reopened, and ones that no longer apply are set to *Auto-Cleared*. Resolved and Waived ones are never recreated. High-severity unresolved items block Finance approval (configurable).

| Rule | Severity |
|---|---|
| Duplicate Claim, Evidence Unclear, Missing Evidence - Self Declaration | High |
| Evidence Amount Mismatch, Evidence Date Outside Window, High Distance, High Value Line, High Claim Total | Medium |

### Commute rule
A line is treated as a home-to-office commute if the employee ticks the box, or if Origin/Destination match the configured home and regular-office keywords. It is blocked unless an enabled `Travel Commute Exception` covers the trip date for that employee.

### Finance approval gate
Requires: no unresolved High exceptions (if enabled), total sanctioned above zero, and Finance Remarks if the total sanctioned is below the total claimed. Sanctioned amounts can never exceed claimed amounts.

---

## Accounting integration (HRMS)

HRMS is **optional** and detected at runtime (`utils.hrms_installed()`).

Recommended flow on an HRMS site:

1. Claim reaches **Finance Approved**.
2. **Finance > Create Expense Claim** creates a *draft* Expense Claim, one row per trip, using the sanctioned amounts and the mode to Expense Claim Type mapping.
3. Finance approves and submits the Expense Claim in the normal way.
4. **Finance > Create Payment Entry** (visible when the Expense Claim is submitted and unpaid) opens HRMS's own Payment Entry (or Journal Entry, per Accounts Settings) unsaved.
5. On submit/cancel of a Payment Entry or Journal Entry referencing the Expense Claim, a `doc_events` hook updates **Payment Reference** and **Payment Date** on the claim. Opening the claim also syncs. Cancelled payments are removed from the reference.
6. **Mark Processed.**

Rules:
- **Processed requires an approved Expense Claim**: submitted (`docstatus = 1`) with `approval_status = Approved`. Without HRMS there is no Expense Claim, so a Payment Reference is required instead.
- A manually typed Payment Reference (for example a bank UTR) is left alone unless real payment documents exist.
- Cancelling a claim is blocked while its Expense Claim is submitted.

---

## Reports

All are Script Reports. They use scoped SQL (`permissions.claim_scope_sql`), so non-privileged users only see claims they are allowed to see.

| Report | Description | Roles |
|---|---|---|
| Travel Claim Register | Line-level register with all key fields | All travel roles |
| Travel Mode-wise Cost | Count, km, claimed and sanctioned per mode, with chart | All |
| Travel Employee Department Summary | Group by Employee / Department / Month | All |
| Travel Project Customer Cost | Group by Project / Customer / Cost Center | All |
| Travel Pending Approvals | Claims awaiting manager or Finance, with days pending | All |
| Travel Rejected and Returned Claims | Reasons and corrected-from links | All |
| Travel No Formal Bill Claims | No-bill lines with evidence status | All |
| Travel Evidence Exceptions | Evidence-related flagged issues | All (scoped) |
| Travel Rate History | All rates with Active / Expired / Future / Disabled status and usage count | All |
| Travel Monthly Finance Export | One row per approved/processed claim with mileage and fare split, Expense Claim and payment details | Finance, Policy Admin, Auditor, System Manager |
| Travel Claim Audit Trail | Field-level change history from `Version` | Finance, Policy Admin, Auditor, System Manager |

Common filters: company, dates, employee, department, travel mode, mode group (Mileage / Actual Fare), status, cost centre, project, customer, group-by.

---

## Scheduled jobs

Defined in `hooks.py` under `scheduler_events` and implemented in `tasks.py`. Jobs only read, notify and add exception records; they never rewrite historical transactions. Each runs inside its own try/except and logs to the Error Log on failure.

| Schedule | Job | Behaviour |
|---|---|---|
| Daily | `notify_ageing_approvals` | Reminds the manager (Submitted) or Finance (Manager Approved) when a claim has waited longer than *Remind Approvers After* days |
| Daily | `remind_unresolved_exceptions` | Summarises open exceptions older than *Remind Unresolved Exceptions After* days to Finance |
| Daily | `flag_rate_gaps` | Alerts Policy Admins if a mileage mode has no active global rate, or a rate ends within 7 days |
| Weekly | `detect_duplicate_patterns` | Finds same employee/date/mode/route/amount across live claims (last 60 days) and logs a High exception on the later claim |
| Monthly | `send_monthly_summary` | If enabled, sends last month's totals by mode to Finance |

Notifications use the in-app *Notification Log*; email follows each user's own Notification Settings. Ensure the Frappe scheduler is enabled (`bench --site <site> enable-scheduler`).

---

## Whitelisted API

Called as `POST /api/method/travel_reimbursement.api.<method>` (or via `frappe.call`).

| Method | Arguments | Purpose |
|---|---|---|
| `get_my_employee` | | Employee linked to the current user |
| `get_claim_defaults` | `employee` | Header defaults (name, department, company, approver, cost centre) |
| `get_applicable_rate` | `travel_mode, trip_date, company?, department?` | Rate preview (the server recalculates on save) |
| `get_policy_snapshot` | | Evidence/declaration texts, allowed files, HRMS flag |
| `create_corrected_claim` | `claim_name` | Copy a Rejected claim into a new Draft |
| `create_expense_claim` | `claim_name` | Create the draft HRMS Expense Claim (Finance) |
| `get_payment_status` | `claim_name` | Expense Claim state, payment documents; also syncs Payment Reference |
| `make_payment_entry` | `claim_name` | Unsaved Payment Entry / Journal Entry via HRMS builders (Finance) |

Standard REST access to the DocTypes (`/api/resource/Travel Reimbursement Claim`) respects the same permissions and validation as the UI.

---

## Hooks and extension points

`hooks.py` registers:

| Hook | Purpose |
|---|---|
| `before_install`, `after_install`, `after_migrate` | Roles, workflow, seed data |
| `doc_events["File"].validate` | Force private, validate extension and size for files attached to claims |
| `doc_events["Payment Entry" / "Journal Entry"]` `on_submit`, `on_cancel` | Sync Payment Reference / Date to the claim |
| `permission_query_conditions` | Row-level scoping for claims and exceptions |
| `has_permission` | Document-level scoping for claims and exceptions |
| `ignore_links_on_delete` | Lets a Draft claim be deleted together with its exception records |
| `scheduler_events` | The jobs above |

**Policy knobs** live in *Travel Policy Settings*. **Constants** (modes, states, roles, review-lock whitelists) live in `constants.py`. To add a travel mode, add it to `ALL_MODES`/`FARE_MODES`, to the `Select` options on `Travel Claim Line.travel_mode` and `Travel Expense Mapping.travel_mode`, and to report filters.

---

## Project structure

```
travel_reimbursement/                       # repository root
├── pyproject.toml
├── README.md
├── license.txt
└── travel_reimbursement/                   # python package
    ├── hooks.py
    ├── constants.py                        # states, roles, modes, review-lock whitelists
    ├── install.py                          # roles, workflow, seed rates, Expense Claim Types
    ├── api.py                              # whitelisted methods
    ├── permissions.py                      # row-level scoping
    ├── tasks.py                            # scheduled jobs
    ├── modules.txt
    ├── patches.txt
    ├── utils/
    │   ├── __init__.py                     # settings and role helpers
    │   ├── rate_engine.py                  # effective-dated rate selection
    │   ├── validation.py                   # calculation and submission validation
    │   ├── evidence_validation.py          # evidence rules, private-file enforcement
    │   ├── duplicate_detection.py
    │   ├── exceptions.py                   # exception evaluation and sync
    │   ├── payments.py                     # payment-reference sync from Expense Claim payments
    │   ├── notifications.py
    │   └── report_queries.py               # shared scoped queries for reports
    ├── tests/
    │   ├── test_rate_engine.py             # pure logic
    │   └── test_claim.py                   # integration tests
    └── travel_reimbursement/               # the Frappe module
        ├── doctype/
        │   ├── travel_reimbursement_claim/ # .json .py .js
        │   ├── travel_claim_line/
        │   ├── travel_rate_master/
        │   ├── travel_policy_settings/
        │   ├── travel_expense_mapping/
        │   ├── travel_claim_exception/
        │   └── travel_commute_exception/
        ├── report/                         # 11 script reports (.json .py .js each)
        └── workspace/travel_reimbursement/
```

---

## Development and testing

```bash
# developer mode so DocType JSON edits are written back to the app
bench set-config -g developer_mode 1

# run tests
bench --site <site-name> run-tests --app travel_reimbursement
bench --site <site-name> run-tests --app travel_reimbursement --module travel_reimbursement.tests.test_rate_engine
```

- `test_rate_engine.py` needs no database: acceptance arithmetic (80 km car, 50 km two-wheeler) and rate-precedence selection.
- `test_claim.py` is an integration suite for a site with ERPNext: mileage and fare calculation, evidence blocking, missing-route blocking, home-to-office blocking, rate-immutability, and unauthorised access.

**Lint:** `python -m pyflakes travel_reimbursement`.

When you change a DocType JSON by hand, bump its `modified` timestamp so `bench migrate` syncs it.

### Test status
The code has been statically checked (valid JSON, lint-clean Python, parsed JavaScript) and the pure-logic tests pass. **It has not yet been run end-to-end on a live bench.** Run the integration tests and one full manual claim on a staging site before production use.

---

## Upgrade and uninstall

**Upgrade**
```bash
cd apps/travel_reimbursement && git pull
cd ~/frappe-bench
bench --site <site-name> migrate
bench build --app travel_reimbursement
```
Migration re-syncs DocTypes and reports. The workflow is created only if it does not exist, so edits you made to it are kept. Seed rates are only created at first install.

**Uninstall**
```bash
bench --site <site-name> uninstall-app travel_reimbursement
```
Roles, the workflow and its states, and any claims already created are not removed automatically; delete them manually if required. Cancelled/approved claims and their history are accounting records, so keep them.

---

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Form buttons or texts missing after an update | Run `bench build --app travel_reimbursement` and hard-refresh the browser (Ctrl+Shift+R) |
| "No approver found" on submit | Set Expense Approver / Reports To on the employee, or a Default Manager Approver in Settings; the approver needs `Travel Approver` |
| "No applicable ... rate found" | No enabled `Travel Rate Master` covers that mode and trip date. Add one |
| Workflow actions unavailable | The user lacks the role for that state, or is the claimant (self-approval is blocked) |
| Cannot edit a rate | It is already used by claims. End it with *Effective To* and create a new record |
| Create Expense Claim fails on a type | The Expense Claim Type has no default account for the company, or the mapping row names a type that does not exist |
| Create Payment Entry button missing | The Expense Claim is not submitted yet, is already paid, or HRMS is not installed |
| Reminders and jobs never run | Scheduler disabled: `bench --site <site> enable-scheduler`. Check *Scheduled Job Log* and *Error Log* |
| Evidence upload refused | Extension or size outside *Travel Policy Settings* limits |
| Employee link fails | The user lacks read access on Employee; give the standard `Employee` role |

Server errors raised by background jobs and hooks are written to **Error Log** with titles starting *Travel Reimbursement*.

---

## Design decisions and limitations

- **Rejected is terminal.** The BRD allows correction and resubmission; the Tech document ends the workflow at Rejected. They are reconciled with *Create Corrected Claim*.
- **No OCR.** Evidence amounts and dates are typed by the employee and compared with the claim, as the Tech document specifies.
- **One attachment per line.** Multiple proofs per line would require a child table.
- **Single currency per site.** Amounts use the site's currency formatting; no per-claim currency conversion.
- **Commute keywords are heuristics.** Keep the regular-office keywords specific, or rely on the explicit checkbox.
- **Approver model.** One approver per claim (Expense Approver, then Reports To, then default). There is no amount-based multi-level routing; add a workflow condition if needed.
- **Notifications** use in-app Notification Log entries and honour each user's email notification settings. Custom email templates are not included.
- **HRMS builders** (`get_payment_entry_for_employee`, `make_bank_entry`) are imported lazily; if a future HRMS version moves them, `make_payment_entry` reports a clear message and the Payment Entry can be created from the Expense Claim directly.

---

## License

MIT. See `license.txt`.
