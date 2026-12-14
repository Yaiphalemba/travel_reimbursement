frappe.query_reports["Travel Pending Approvals"] = {
	filters: [
		{"fieldname": "company", "label": "Company", "fieldtype": "Link", "options": "Company"},
		{"fieldname": "department", "label": "Department", "fieldtype": "Link", "options": "Department"},
		{"fieldname": "manager_approver", "label": "Manager", "fieldtype": "Link", "options": "User"}
	],
};
