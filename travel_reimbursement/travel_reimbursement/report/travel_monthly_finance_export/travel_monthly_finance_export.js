frappe.query_reports["Travel Monthly Finance Export"] = {
	filters: [
		{"fieldname": "company", "label": "Company", "fieldtype": "Link", "options": "Company"},
		{"fieldname": "department", "label": "Department", "fieldtype": "Link", "options": "Department"},
		{"fieldname": "from_date", "label": "Posting From", "fieldtype": "Date", "reqd": 1, "default": frappe.datetime.month_start()},
		{"fieldname": "to_date", "label": "Posting To", "fieldtype": "Date", "reqd": 1, "default": frappe.datetime.month_end()},
		{"fieldname": "workflow_state", "label": "Status", "fieldtype": "Select", "options": "\nFinance Approved\nProcessed"}
	],
};
