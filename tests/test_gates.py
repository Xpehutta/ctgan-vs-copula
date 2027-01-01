#!/usr/bin/env python3
"""Unit tests for the shared quality gates and business-rule audit helpers.

Run:  ~/opt/ctgan-venv/bin/python -m unittest discover -s tests -v
"""
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import gates  # noqa: E402
from audit_synth_rules import postprocess, violations  # noqa: E402


class TestGates(unittest.TestCase):
    def test_pass_inside_gates(self):
        self.assertTrue(gates.passes_gates(0.04, {"web": 0.19, "app": -0.19, "pos": 0.0}))

    def test_fail_on_ks(self):
        self.assertFalse(gates.passes_gates(0.05, {"web": 0.0}))

    def test_fail_on_one_channel_drift(self):
        self.assertFalse(gates.passes_gates(0.01, {"web": 0.21, "app": 0.0, "pos": 0.0}))


class TestBusinessRules(unittest.TestCase):
    def test_violations_detected(self):
        df = pd.DataFrame({
            "amount": [-5.0, 100.0, 250.0, 300.0],
            "is_big": [0, 1, 1, 0],
        })
        v = violations(df)
        self.assertEqual(v["rows"], 4)
        self.assertEqual(v["negative_amount"], 1)
        self.assertEqual(v["small_flagged_big"], 1)
        self.assertEqual(v["big_flagged_small"], 1)
        self.assertEqual(v["is_big_mismatch"], 2)
        self.assertEqual(v["any_rule_violation"], 3)

    def test_postprocess_clears_violations(self):
        df = pd.DataFrame({"amount": [-5.0, 0.0, 100.0, 250.0], "is_big": [1, 1, 0, 0]})
        fixed = postprocess(df)
        v = violations(fixed)
        self.assertEqual(v["any_rule_violation"], 0)
        self.assertEqual(fixed["amount"].min(), gates.MIN_AMOUNT)
        self.assertEqual(fixed.loc[3, "is_big"], 1)

    def test_clean_frame(self):
        df = pd.DataFrame({"amount": [10.0, 200.0, 200.01], "is_big": [0, 0, 1]})
        self.assertEqual(violations(df)["any_rule_violation"], 0)


if __name__ == "__main__":
    unittest.main()
