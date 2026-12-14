frappe.query_reports["Travel Project Customer Cost"] = {
	filters: [
		{"fieldname": "company", "label": "Company", "fieldtype": "Link", "options": "Company"},
		{"fieldname": "from_date", "label": "From Date", "fieldtype": "Date", "default": frappe.datetime.add_months(frappe.datetime.get_today(), -1)},
		{"fieldname": "to_date", "label": "To Date", "fieldtype": "Date", "default": frappe.datetime.get_today()},
		{"fieldname": "employee", "label": "Employee", "fieldtype": "Link", "options": "Employee"},
		{"fieldname": "department", "label": "Department", "fieldtype": "Link", "options": "Department"},
		{"fieldname": "travel_mode", "label": "Travel Mode", "fieldtype": "Select", "options": "\nCar\nTwo-Wheeler\nMetro\nRail\nBus\nAuto\nE-rickshaw\nTaxi\nToll\nParking\nOther"},
		{"fieldname": "mode_group", "label": "Mode Group", "fieldtype": "Select", "options": "\nMileage\nActual Fare"},
		{"fieldname": "workflow_state", "label": "Status", "fieldtype": "Select", "options": "\nDraft\nSubmitted\nManager Approved\nFinance Approved\nProcessed\nReturned\nRejected\nCancelled"},
		{"fieldname": "cost_center", "label": "Cost Centre", "fieldtype": "Link", "options": "Cost Center"},
		{"fieldname": "project", "label": "Project", "fieldtype": "Link", "options": "Project"},
		{"fieldname": "customer", "label": "Customer", "fieldtype": "Link", "options": "Customer"},
		{"fieldname": "group_by", "label": "Group By", "fieldtype": "Select", "options": "Project\nCustomer\nCost Center", "default": "Project"}
	],
};
