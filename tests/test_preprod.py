"""Small deterministic tests for the linked payments generator."""
import csv
from collections import Counter
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest

from fsldm.preprod.generate import generate


class TestPreprod(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "data"

    def read(self, table):
        with (self.out / (table + ".csv")).open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_seed_and_event_count(self):
        first = generate(self.out, 40, 2400, 7)
        self.assertEqual(len(self.read("event")), 2400)
        self.assertEqual(first, generate(self.out, 40, 2400, 7))
        self.assertNotEqual(first["sha256"]["event"], generate(self.out, 40, 2400, 8)["sha256"]["event"])

    def test_invalid_budget_before_writing(self):
        with self.assertRaisesRegex(ValueError, "scheduled payments"):
            generate(self.out, 2, 84)
        self.assertFalse(self.out.exists())

    def test_internal_payments_link_balanced_legs_to_employers(self):
        generate(self.out, 40, 2400)
        employers = {r["party_id"]: r["employer_id"] for r in self.read("customer")}
        events = self.read("event")
        salaries = Counter()
        for pair in self.read("transfer"):
            debit = events[int(pair["debit_event_id"])-1]
            credit = events[int(pair["credit_event_id"])-1]
            self.assertEqual((debit["direction"], credit["direction"]), ("D", "C"))
            self.assertNotEqual(debit["party_id"], credit["party_id"])
            for key in ("amount", "currency", "event_ts", "description"):
                self.assertEqual(debit[key], credit[key])
            if pair["kind"] == "PAYROLL":
                self.assertEqual(employers[credit["party_id"]], debit["party_id"])
                salaries[credit["party_id"], credit["event_ts"][:7]] += 1
        self.assertEqual(len(salaries), 40 * 12)
        self.assertEqual(set(salaries.values()), {1})

    def test_balances_do_not_overdraw(self):
        generate(self.out, 1000, 60000, 13)
        balances = {r["arrangement_id"]: Decimal(r["opening_balance"]) for r in self.read("opening")}
        for e in sorted(self.read("event"), key=lambda r: r["event_ts"]):
            if e["event_type"] == "TRANSACTION":
                aid = e["arrangement_id"]
                balances[aid] += Decimal(e["amount"]) * (1 if e["direction"] == "C" else -1)
                self.assertGreaterEqual(balances[aid], 0)
