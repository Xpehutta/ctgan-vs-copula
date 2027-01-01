#!/usr/bin/env python3
"""Unit tests for the shared quality gates and business-rule audit helpers.

Run:  ~/opt/ctgan-venv/bin/python -m unittest discover -s tests -v
"""
import json
import multiprocessing
import os
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import gates  # noqa: E402
import runlog  # noqa: E402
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

    def test_zero_below_min_and_nonfinite_are_invalid(self):
        # review 2027-01-01: amount = 0 and amount < MIN_AMOUNT must not pass
        df = pd.DataFrame({
            "amount": [0.0, 0.005, float("nan"), float("inf"), 0.01, 50.0],
            "is_big": [0, 0, 0, 0, 0, 0],
        })
        v = violations(df)
        self.assertEqual(v["invalid_amount"], 4)
        self.assertEqual(v["zero_amount"], 1)
        self.assertEqual(v["any_rule_violation"], 4)

    def test_bad_is_big_values_are_rejected(self):
        df = pd.DataFrame({"amount": [10.0, 300.0, 50.0], "is_big": [0, 1, 2]})
        v = violations(df)
        self.assertEqual(v["bad_is_big_value"], 1)
        self.assertEqual(v["any_rule_violation"], 1)

    def test_infinite_flag_does_not_crash_audit(self):
        # review 2027-01-01: inf in is_big must be reported, not raise in astype(int)
        df = pd.DataFrame({"amount": [10.0, 300.0, 50.0, 60.0],
                           "is_big": [0, 1, float("inf"), float("-inf")]})
        v = violations(df)
        self.assertEqual(v["bad_is_big_value"], 2)
        self.assertEqual(v["any_rule_violation"], 2)

    def test_infinite_amount_is_invalid(self):
        df = pd.DataFrame({"amount": [float("inf"), 10.0], "is_big": [0, 0]})
        self.assertEqual(violations(df)["invalid_amount"], 1)


def _record_worker(args):
    path, i = args
    runlog.record_run(f"r{i}", {"ks": 0.01 * i, "drift": {"web": 0.0}}, path=path)


class TestRunlog(unittest.TestCase):
    def _tmp_runs(self):
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"runs": []}, f)
        return path

    def test_concurrent_writers_do_not_lose_runs(self):
        runs_path = self._tmp_runs()
        try:
            ctx = multiprocessing.get_context("fork")
            with ctx.Pool(4) as pool:
                pool.map(_record_worker, [(runs_path, i) for i in range(8)])
            with open(runs_path, encoding="utf-8") as f:
                data = json.load(f)
            names = sorted(r["name"] for r in data["runs"])
            self.assertEqual(names, sorted(f"r{i}" for i in range(8)))
            leftovers = [f for f in os.listdir(os.path.dirname(runs_path))
                         if f.startswith(os.path.basename(runs_path) + ".") and f.endswith(".tmp")]
            self.assertEqual(leftovers, [])
        finally:
            for suffix in ("", ".lock"):
                if os.path.exists(runs_path + suffix):
                    os.unlink(runs_path + suffix)

    def test_record_run_upserts_with_checksum(self):
        runs_path = self._tmp_runs()
        sample = os.path.join(tempfile.mkdtemp(), "synth.csv")
        pd.DataFrame({"amount": [1.0, 2.0], "channel": ["web", "pos"]}).to_csv(sample, index=False)
        try:
            metrics = {"ks": 0.123456, "tv_chan": 0.05, "gate_pass": False,
                       "drift": {"web": 0.1, "app": -0.2, "pos": 0.05}}
            e = runlog.record_run("r1", metrics, method="ctgan", seed=7,
                                  config={"epochs": 300}, sample_path=sample, path=runs_path)
            self.assertEqual(e["sample_sha256"], runlog.sha256_file(sample))
            self.assertEqual(e["epochs"], 300)

            # upsert, not append
            runlog.record_run("r1", dict(metrics, ks=0.2), path=runs_path)
            with open(runs_path, encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(len(data["runs"]), 1)
            self.assertEqual(data["runs"][0]["ks"], 0.2)

            entry = {"name": "r1", "sample": os.path.relpath(sample, runlog.HERE),
                     "sample_sha256": runlog.sha256_file(sample)}
            self.assertIsNone(runlog.check_sample(entry))
            with open(sample, "ab") as f:
                f.write(b"\n")
            self.assertIn("changed since metrics", runlog.check_sample(entry))
        finally:
            os.unlink(runs_path)


if __name__ == "__main__":
    unittest.main()
