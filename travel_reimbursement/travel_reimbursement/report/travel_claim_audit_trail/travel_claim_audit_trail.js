frappe.query_reports["Travel Claim Audit Trail"] = {
	filters: [
		{"fieldname": "claim", "label": "Claim", "fieldtype": "Link", "options": "Travel Reimbursement Claim"},
		{"fieldname": "from_date", "label": "From Date", "fieldtype": "Date", "default": frappe.datetime.add_months(frappe.datetime.get_today(), -1)},
		{"fieldname": "to_date", "label": "To Date", "fieldtype": "Date", "default": frappe.datetime.get_today()}
	],
};
