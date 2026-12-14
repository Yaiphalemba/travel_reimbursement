frappe.query_reports["Travel No Formal Bill Claims"] = {
	filters: [
		{"fieldname": "company", "label": "Company", "fieldtype": "Link", "options": "Company"},
		{"fieldname": "from_date", "label": "From Date", "fieldtype": "Date", "default": frappe.datetime.add_months(frappe.datetime.get_today(), -1)},
		{"fieldname": "to_date", "label": "To Date", "fieldtype": "Date", "default": frappe.datetime.get_today()},
		{"fieldname": "employee", "label": "Employee", "fieldtype": "Link", "options": "Employee"},
		{"fieldname": "department", "label": "Department", "fieldtype": "Link", "options": "Department"},
		{"fieldname": "workflow_state", "label": "Status", "fieldtype": "Select", "options": "\nDraft\nSubmitted\nManager Approved\nFinance Approved\nProcessed\nReturned\nRejected\nCancelled"}
	],
};
