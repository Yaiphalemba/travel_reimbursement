"""Pure-logic tests: no database needed."""
import unittest

from travel_reimbursement.utils.rate_engine import mileage_amount, pick_best


class TestRateEngine(unittest.TestCase):
    def test_acceptance_examples(self):
        self.assertEqual(mileage_amount(80, 15), 1200)  # Car 80 km
        self.assertEqual(mileage_amount(50, 7), 350)  # Two-wheeler 50 km

    def test_specificity_precedence(self):
        glob = {"name": "g", "effective_from": "2026-01-01"}
        comp = {"name": "c", "company": "ACME", "effective_from": "2026-01-01"}
        dept = {"name": "d", "department": "Sales - A", "effective_from": "2026-01-01"}
        both = {"name": "b", "company": "ACME", "department": "Sales - A", "effective_from": "2026-01-01"}
        self.assertEqual(pick_best([glob, comp], "ACME", "Sales - A")["name"], "c")
        self.assertEqual(pick_best([glob, comp, dept], "ACME", "Sales - A")["name"], "d")
        self.assertEqual(pick_best([glob, comp, dept, both], "ACME", "Sales - A")["name"], "b")
        self.assertEqual(pick_best([glob, comp], "OTHER", None)["name"], "g")

    def test_latest_effective_wins_within_scope(self):
        old = {"name": "old", "effective_from": "2025-01-01"}
        new = {"name": "new", "effective_from": "2026-01-01"}
        self.assertEqual(pick_best([old, new])["name"], "new")

    def test_none(self):
        self.assertIsNone(pick_best([]))
