frappe.query_reports["Travel Rejected and Returned Claims"] = {
	filters: [
		{"fieldname": "company", "label": "Company", "fieldtype": "Link", "options": "Company"},
		{"fieldname": "employee", "label": "Employee", "fieldtype": "Link", "options": "Employee"},
		{"fieldname": "from_date", "label": "From Date", "fieldtype": "Date", "default": frappe.datetime.add_months(frappe.datetime.get_today(), -1)},
		{"fieldname": "to_date", "label": "To Date", "fieldtype": "Date", "default": frappe.datetime.get_today()}
	],
};
