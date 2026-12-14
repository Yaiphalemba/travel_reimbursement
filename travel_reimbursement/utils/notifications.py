import frappe


def notify_users(users, subject, message, doctype=None, name=None):
    """In-app Notification Log (users' own Notification Settings decide on email)."""
    for user in {u for u in (users or []) if u and u not in ("Guest", "Administrator")}:
        try:
            if not frappe.db.get_value("User", user, "enabled"):
                continue
            frappe.get_doc(
                {
                    "doctype": "Notification Log",
                    "for_user": user,
                    "type": "Alert",
                    "subject": subject,
                    "email_content": message,
                    "document_type": doctype,
                    "document_name": name,
                }
            ).insert(ignore_permissions=True)
        except Exception:
            frappe.log_error(title="Travel Reimbursement: notification failed")
