// Server code is the source of truth for rates, amounts and policy checks.
// This script only previews them and keeps the form pleasant.

const MILEAGE_MODES = ["Car", "Two-Wheeler"];
const EDITABLE_STATES = ["", "Draft", "Returned"];

frappe.ui.form.on("Travel Reimbursement Claim", {
	setup(frm) {
		frm.set_query("cost_center", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("cost_center", "lines", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("project", () => ({ filters: { company: frm.doc.company } }));
		frm.set_query("project", "lines", () => ({ filters: { company: frm.doc.company } }));
	},

	onload(frm) {
		if (frm.is_new()) {
			const today = frappe.datetime.get_today();
			if (!frm.doc.posting_date) frm.set_value("posting_date", today);
			if (!frm.doc.from_date) frm.set_value("from_date", frappe.datetime.month_start());
			if (!frm.doc.to_date) frm.set_value("to_date", today);
			if (!frm.doc.employee) {
				frappe.call({
					method: "travel_reimbursement.api.get_my_employee",
					callback: (r) => r.message && frm.set_value("employee", r.message),
				});
			}
		}
	},

	refresh(frm) {
		frm.trigger("lock_employee_field");
		frm.trigger("show_headline");
		// Frappe clears custom buttons on every refresh, so (re)add them every time.
		frm.trigger("add_custom_buttons");
		// Policy texts need a server round-trip: load once, then render.
		load_policy(frm).then(() => frm.trigger("render_policy_texts"));
	},

	lock_employee_field(frm) {
		// Only HR/System Manager can file on behalf of someone else (server enforces this too).
		const on_behalf = frappe.user.has_role(["System Manager", "Travel Policy Admin"]);
		frm.set_df_property("employee", "read_only", on_behalf ? 0 : 1);
	},

	show_headline(frm) {
		if (frm.is_new()) return;
		const open = frm.doc.open_exception_count || 0;
		if (open) {
			frm.dashboard.set_headline_alert(
				__("{0} open policy exception(s) - Finance will review them.", [open]),
				"orange"
			);
		}
		if (frm.doc.workflow_state === "Returned" && frm.doc.return_reason) {
			frm.dashboard.set_headline_alert(
				__("Returned for correction: {0}", [frappe.utils.escape_html(frm.doc.return_reason)]),
				"orange"
			);
		}
		if (frm.doc.workflow_state === "Rejected" && frm.doc.rejection_reason) {
			frm.dashboard.set_headline_alert(
				__("Rejected: {0}", [frappe.utils.escape_html(frm.doc.rejection_reason)]),
				"red"
			);
		}
	},

	render_policy_texts(frm) {
		const p = frm.policy;
		if (!p) return;
		const reminder = p.evidence_reminder
			? `<div class="text-muted small" style="margin-bottom:8px">
				<b>${__("Evidence reminder")}:</b> ${frappe.utils.escape_html(p.evidence_reminder)}
				${p.allowed_file_extensions ? `<br>${__("Allowed files")}: ${frappe.utils.escape_html(p.allowed_file_extensions)} (${__("max")} ${p.max_attachment_size_mb || "-"} MB)` : ""}
			   </div>`
			: "";
		frm.get_field("evidence_help") && frm.get_field("evidence_help").$wrapper.html(reminder);
		frm.get_field("declaration_html") &&
			frm.get_field("declaration_html").$wrapper.html(
				`<p class="text-muted">${frappe.utils.escape_html(p.declaration_text || "")}</p>`
			);
	},

	add_custom_buttons(frm) {
		if (frm.is_new()) return;
		const state = frm.doc.workflow_state || "Draft";

		if (frm.doc.open_exception_count) {
			frm.add_custom_button(
				__("Open Exceptions"),
				() => frappe.set_route("List", "Travel Claim Exception", { claim: frm.doc.name }),
				__("View")
			);
		}

		const is_finance = frappe.user.has_role(["Travel Finance", "Travel Policy Admin", "System Manager"]);
		if (["Finance Approved", "Processed"].includes(state) && is_finance) {
			add_finance_buttons(frm);
		}

		if (state === "Rejected") {
			frm.add_custom_button(__("Create Corrected Claim"), () =>
				frappe.call({
					method: "travel_reimbursement.api.create_corrected_claim",
					args: { claim_name: frm.doc.name },
					freeze: true,
					callback: (r) => r.message && frappe.set_route("Form", frm.doctype, r.message),
				})
			);
		}
	},

	employee(frm) {
		if (!frm.doc.employee) return;
		frappe.call({
			method: "travel_reimbursement.api.get_claim_defaults",
			args: { employee: frm.doc.employee },
			callback: (r) => {
				const d = r.message || {};
				["employee_name", "department", "company", "employee_user", "manager_approver"].forEach(
					(f) => d[f] !== undefined && frm.set_value(f, d[f])
				);
				if (d.cost_center && !frm.doc.cost_center) frm.set_value("cost_center", d.cost_center);
			},
		});
	},

	// Reason / reference prompts before workflow buttons run.
	//
	// Two Frappe behaviours shape this:
	//  1. frappe.dom.freeze() is called BEFORE this event and only released after
	//     apply_workflow finishes -> we unfreeze while the dialog is open and on dismiss.
	//  2. apply_workflow() reloads the doc from the DB and ignores edits sitting in the
	//     browser. So the values must be SAVED first (frappe.client.set_value), which also
	//     runs the server validation/review-lock, and only then does the workflow run.
	before_workflow_action(frm) {
		const action = frm.selected_workflow_action;

		const ask = (title, fields, to_values) =>
			new Promise((resolve) => {
				let confirmed = false;
				frappe.dom.unfreeze();
				const d = new frappe.ui.Dialog({
					title,
					fields,
					primary_action_label: __("Confirm"),
					primary_action(values) {
						confirmed = true;
						const updates = to_values(values);
						d.hide();
						frappe.dom.freeze();
						frappe
							.xcall("frappe.client.set_value", {
								doctype: frm.doctype,
								name: frm.doc.name,
								fieldname: updates,
							})
							.then((saved) => {
								// keep the form in step so the workflow call isn't rejected as stale
								Object.assign(frm.doc, updates, saved && saved.modified ? { modified: saved.modified } : {});
								resolve();
							})
							.catch(() => {
								frappe.dom.unfreeze();
								frm.selected_workflow_action = null; // validation failed: nothing runs
							});
					},
				});
				d.onhide = () => {
					if (!confirmed) {
						frappe.dom.unfreeze();
						frm.selected_workflow_action = null; // cancelled: nothing runs
					}
				};
				d.show();
			});

		if (action === "Return for Correction") {
			return ask(
				__("Return for Correction"),
				[{ fieldname: "reason", label: __("What should the employee fix?"), fieldtype: "Small Text", reqd: 1 }],
				(v) => ({ return_reason: v.reason })
			);
		}
		if (action === "Reject") {
			return ask(
				__("Reject Claim"),
				[{ fieldname: "reason", label: __("Rejection reason"), fieldtype: "Small Text", reqd: 1 }],
				(v) => ({ rejection_reason: v.reason })
			);
		}
		if (action === "Mark Processed" && !frm.doc.expense_claim && frm.policy && frm.policy.hrms) {
			// HRMS site: Processed needs an approved Expense Claim, a payment reference alone is not enough.
			frappe.dom.unfreeze();
			frm.selected_workflow_action = null;
			frappe.msgprint({
				title: __("Expense Claim required"),
				indicator: "orange",
				message: __("Create the Expense Claim (Finance menu) and get it approved before marking this claim Processed."),
			});
			return new Promise(() => {}); // stop here; nothing runs
		}
		if (action === "Mark Processed" && !frm.doc.expense_claim) {
			return ask(
				__("Mark Processed"),
				[
					{ fieldname: "ref", label: __("Payment Reference"), fieldtype: "Data", reqd: 1 },
					{ fieldname: "dt", label: __("Payment Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
				],
				(v) => ({ payment_reference: v.ref, payment_date: v.dt })
			);
		}
		if (action === "Mark Processed" && frm.doc.expense_claim) {
			// Pull Payment Reference / Date from the Expense Claim's payments (saved server-side;
			// apply_workflow reloads from the DB, so nothing else is needed here).
			return frappe
				.xcall("travel_reimbursement.api.get_payment_status", { claim_name: frm.doc.name })
				.catch(() => null);
		}
		// All other actions (Submit, Approve, ...): continue immediately.
		return Promise.resolve();
	},
});

const FINANCE_BUTTONS = ["Create Expense Claim", "Open Expense Claim", "Create Payment Entry", "Open Payment Entry"];

function add_finance_buttons(frm) {
	const group = __("Finance");
	const clear = () => FINANCE_BUTTONS.forEach((l) => frm.remove_custom_button(__(l), group));
	clear();

	if (!frm.doc.expense_claim) {
		frm.add_custom_button(
			__("Create Expense Claim"),
			() =>
				frappe.call({
					method: "travel_reimbursement.api.create_expense_claim",
					args: { claim_name: frm.doc.name },
					freeze: true,
					callback: (r) => r.message && frappe.set_route("Form", "Expense Claim", r.message),
				}),
			group
		);
		return;
	}

	frm.add_custom_button(
		__("Open Expense Claim"),
		() => frappe.set_route("Form", "Expense Claim", frm.doc.expense_claim),
		group
	);

	// Payment buttons depend on the Expense Claim's live state, so ask the server.
	frappe.xcall("travel_reimbursement.api.get_payment_status", { claim_name: frm.doc.name }).then((st) => {
		if (st.synced) {
			// Payment Reference / Date were just filled in from a payment: show them.
			frm.reload_doc();
			return;
		}
		// Re-clear the payment buttons in case refresh ran twice while we waited.
		["Create Payment Entry", "Open Payment Entry"].forEach((l) => frm.remove_custom_button(__(l), group));

		if (st.can_create_payment) {
			frm.add_custom_button(
				__("Create Payment Entry"),
				() =>
					frappe.call({
						method: "travel_reimbursement.api.make_payment_entry",
						args: { claim_name: frm.doc.name },
						freeze: true,
						callback: (r) => {
							if (!r.message) return;
							const doc = frappe.model.sync(r.message)[0];
							frappe.set_route("Form", doc.doctype, doc.name);
						},
					}),
				group
			);
		}
		if (st.payments && st.payments.length) {
			frm.add_custom_button(
				__("Open Payment Entry"),
				() => {
					const docs = st.payments;
					if (docs.length === 1) {
						frappe.set_route("Form", docs[0].doctype, docs[0].name);
					} else {
						frappe.set_route("List", docs[0].doctype, { name: ["in", docs.map((d) => d.name)] });
					}
				},
				group
			);
		}
	});
}

function load_policy(frm) {
	if (frm.policy) return Promise.resolve(frm.policy);
	return frappe
		.xcall("travel_reimbursement.api.get_policy_snapshot")
		.then((p) => (frm.policy = p || {}))
		.catch(() => (frm.policy = {}));
}

frappe.ui.form.on("Travel Claim Line", {
	lines_add(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.trip_date) frappe.model.set_value(cdt, cdn, "trip_date", frm.doc.to_date || frappe.datetime.get_today());
	},
	travel_mode: calc_line,
	trip_date: calc_line,
	official_km: calc_line,
	actual_fare: calc_line,
	lines_remove(frm) {
		update_totals(frm);
	},
});

function calc_line(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row.travel_mode) return;

	if (MILEAGE_MODES.includes(row.travel_mode)) {
		frappe.model.set_value(cdt, cdn, "actual_fare", 0);
		if (!row.trip_date) return;
		frappe.call({
			method: "travel_reimbursement.api.get_applicable_rate",
			args: {
				travel_mode: row.travel_mode,
				trip_date: row.trip_date,
				company: frm.doc.company,
				department: frm.doc.department,
			},
			callback: (r) => {
				const rate = r.message ? r.message.rate : 0;
				frappe.model.set_value(cdt, cdn, "applicable_rate", rate);
				frappe.model.set_value(cdt, cdn, "rate_master", r.message ? r.message.rate_master : null);
				frappe.model.set_value(cdt, cdn, "amount", flt(row.official_km) * flt(rate));
				if (!rate) {
					frappe.show_alert({
						message: __("No {0} rate is configured for {1}. Ask your Policy Admin.", [row.travel_mode, row.trip_date]),
						indicator: "orange",
					});
				}
				update_totals(frm);
			},
		});
	} else {
		frappe.model.set_value(cdt, cdn, "official_km", 0);
		frappe.model.set_value(cdt, cdn, "applicable_rate", 0);
		frappe.model.set_value(cdt, cdn, "amount", flt(row.actual_fare));
		update_totals(frm);
	}
}

function update_totals(frm) {
	let total = 0;
	(frm.doc.lines || []).forEach((r) => (total += flt(r.amount)));
	frm.set_value("total_claimed_amount", total);
}
