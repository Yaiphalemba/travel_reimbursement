frappe.query_reports["Travel Evidence Exceptions"] = {
	filters: [
		{"fieldname": "rule", "label": "Rule", "fieldtype": "Select", "options": "\nMissing Evidence - Self Declaration\nEvidence Amount Mismatch\nEvidence Date Outside Window\nEvidence Unclear"},
		{"fieldname": "status", "label": "Status", "fieldtype": "Select", "options": "\nOpen\nUnder Review\nResolved\nWaived\nAuto-Cleared"},
		{"fieldname": "severity", "label": "Severity", "fieldtype": "Select", "options": "\nLow\nMedium\nHigh"},
		{"fieldname": "employee", "label": "Employee", "fieldtype": "Link", "options": "Employee"},
		{"fieldname": "from_date", "label": "From Date", "fieldtype": "Date", "default": frappe.datetime.add_months(frappe.datetime.get_today(), -1)}
	],
};
