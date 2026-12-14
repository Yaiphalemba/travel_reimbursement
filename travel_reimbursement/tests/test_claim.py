"""Integration tests (need a site with ERPNext): bench --site <site> run-tests --app travel_reimbursement

They exercise the BRD acceptance criteria end to end. Company/Employee are
created on the fly if the site has none.
"""
import frappe
from frappe.utils import add_days, today

try:  # Frappe 16
    from frappe.tests import IntegrationTestCase as _Base
except ImportError:  # Frappe 15
    from frappe.tests.utils import FrappeTestCase as _Base

from travel_reimbursement.constants import CLAIM_DT


def _employee():
    name = frappe.db.get_value("Employee", {"status": "Active"}, "name")
    if name:
        return frappe.get_doc("Employee", name)
    company = frappe.db.get_value("Company", {}, "name")
    if not company:
        raise unittest_skip("No Company on this site")
    emp = frappe.get_doc(
        {
            "doctype": "Employee", "first_name": "Travel Test", "gender": "Male",
            "date_of_birth": "1990-01-01", "date_of_joining": "2020-01-01",
            "company": company, "status": "Active",
        }
    ).insert(ignore_permissions=True)
    return emp


def unittest_skip(msg):
    import unittest

    return unittest.SkipTest(msg)


class TestTravelClaim(_Base):
    def setUp(self):
        frappe.set_user("Administrator")
        self.emp = _employee()
        self.settings = frappe.get_doc("Travel Policy Settings")
        self.settings.allow_self_declaration_without_evidence = 0
        self.settings.require_evidence_for_no_formal_bill = 1
        self.settings.block_home_to_office_commute = 1
        self.settings.default_manager_approver = frappe.session.user
        self.settings.save()
        self.day = add_days(today(), -1)

    def _claim(self, **line):
        base = dict(
            travel_mode="Car", trip_date=self.day, origin="Office", destination="Client Site",
            business_purpose="Client meeting", official_km=80,
        )
        base.update(line)
        doc = frappe.get_doc(
            {"doctype": CLAIM_DT, "employee": self.emp.name, "posting_date": today(),
             "from_date": add_days(self.day, -1), "to_date": today(),
             "declaration_accepted": 1, "lines": [base]}
        )
        return doc

    def test_car_80km(self):
        doc = self._claim().insert()
        self.assertEqual(doc.lines[0].amount, 1200)
        self.assertEqual(doc.total_claimed_amount, 1200)

    def test_two_wheeler_50km(self):
        doc = self._claim(travel_mode="Two-Wheeler", official_km=50).insert()
        self.assertEqual(doc.lines[0].amount, 350)

    def test_metro_actual_fare(self):
        doc = self._claim(travel_mode="Metro", actual_fare=60, official_km=0).insert()
        self.assertEqual(doc.lines[0].amount, 60)
        self.assertEqual(doc.lines[0].applicable_rate, 0)

    def test_no_bill_requires_evidence(self):
        doc = self._claim(travel_mode="Auto", actual_fare=180, no_formal_bill=1, official_km=0).insert()
        doc.workflow_state = "Submitted"
        self.assertRaises(frappe.ValidationError, doc.save)

    def test_missing_route_blocks_submission(self):
        doc = self._claim(origin="").insert()
        doc.workflow_state = "Submitted"
        self.assertRaises(frappe.ValidationError, doc.save)

    def test_home_to_office_blocked(self):
        doc = self._claim(origin="Home", destination="Head Office").insert()
        doc.workflow_state = "Submitted"
        self.assertRaises(frappe.ValidationError, doc.save)

    def test_rate_change_does_not_touch_saved_line(self):
        doc = self._claim().insert()
        rate = frappe.get_doc("Travel Rate Master", doc.lines[0].rate_master)
        self.assertRaises(frappe.ValidationError, setattr_save, rate, "rate", 99)
        doc.reload()
        self.assertEqual(doc.lines[0].amount, 1200)

    def test_unauthorized_user_cannot_read_claim(self):
        doc = self._claim().insert()
        user = "travel.outsider@example.com"
        if not frappe.db.exists("User", user):
            frappe.get_doc({"doctype": "User", "email": user, "first_name": "Outsider",
                            "roles": [{"role": "Travel Employee"}]}).insert(ignore_permissions=True)
        self.assertFalse(frappe.has_permission(CLAIM_DT, "read", doc=doc.name, user=user))


def setattr_save(doc, field, value):
    doc.set(field, value)
    doc.save()
