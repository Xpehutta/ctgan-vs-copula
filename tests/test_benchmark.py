#!/usr/bin/env python3
"""Regression tests for the robustness benchmark harness (review 2027-01-01).

Run:  ~/opt/ctgan-venv/bin/python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import run_benchmark as rb  # noqa: E402
from runlog import _write_atomic, record_run  # noqa: E402

EXTRA = {"exact_vs_train": 0.2, "exact_vs_test": 0.05,
         "rule_violations_raw": 0, "rule_violations_post": 0}


def _metrics(ks=0.1):
    return {"ks": ks, "tv_chan": 0.01, "drift": {"web": 0.05, "app": 0.0, "pos": -0.05},
            "gate_pass": False}


class TestFingerprintAndResume(unittest.TestCase):
    def test_fingerprint_tracks_configuration(self):
        a = rb.experiment_config((42, 43), (7, 13))
        b = rb.experiment_config((42, 43), (7, 13))
        c = rb.experiment_config((42, 43), (7, 13), epochs_override=2)
        self.assertEqual(rb.experiment_fingerprint(a), rb.experiment_fingerprint(b))
        self.assertNotEqual(rb.experiment_fingerprint(a), rb.experiment_fingerprint(c))
        a2 = rb.experiment_config((42, 43), (7, 99))
        self.assertNotEqual(rb.experiment_fingerprint(a), rb.experiment_fingerprint(a2))

    def test_results_file_creation_and_fingerprint_guard(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "bench.json")
        try:
            cfg = rb.experiment_config((42,), (7,))
            fp = rb.experiment_fingerprint(cfg)
            data = rb.ensure_results_file(path, cfg, fp)
            self.assertEqual(data["runs"], [])
            # existing file is reused, not overwritten
            record_run("empirical_quantile|split42|seed7", _metrics(), method="empirical_quantile",
                       seed=7, config={"config_name": "empirical_quantile", "split_seed": 42},
                       path=path)
            again = rb.ensure_results_file(path, cfg, fp)
            self.assertEqual(len(again["runs"]), 1)
            # different config refuses to resume
            cfg2 = rb.experiment_config((42,), (7,), epochs_override=2)
            with self.assertRaises(rb.IncompatibleResultsError):
                rb.ensure_results_file(path, cfg2, rb.experiment_fingerprint(cfg2))
        finally:
            for suffix in ("", ".lock"):
                if os.path.exists(path + suffix):
                    os.unlink(path + suffix)

    def test_summary_path_helper_avoids_overwrite(self):
        self.assertEqual(rb.summary_md_path("/tmp/foo.json"), "/tmp/foo.md")
        self.assertEqual(rb.summary_md_path("/tmp/foo"), "/tmp/foo.md")

    def test_migrate_legacy_fingerprint_enriches_config(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "bench.json")
        try:
            cfg = rb.experiment_config((42,), (7,))
            legacy = {k: v for k, v in cfg.items()
                      if k not in ("fingerprint_version", "fast_methods", "n_rows", "p_chan",
                                   "data_model", "dependencies")}
            legacy_fp = rb.experiment_fingerprint(legacy)
            _write_atomic(path, {"schema": "x", "experiment_config": legacy,
                                 "experiment_fingerprint": legacy_fp, "runs": [], "failures": []})
            data, changed = rb.migrate_results_file(path)
            self.assertTrue(changed)
            self.assertEqual(data["experiment_config"]["fingerprint_version"], 2)
            self.assertEqual(data["experiment_config"]["n_rows"], rb.N)
            self.assertIn("dependencies", data["experiment_config"])
            self.assertEqual(data["experiment_fingerprint"],
                             rb.experiment_fingerprint(data["experiment_config"]))
            self.assertNotEqual(data["experiment_fingerprint"], legacy_fp)
            _, changed2 = rb.migrate_results_file(path)
            self.assertFalse(changed2)
        finally:
            for suffix in ("", ".lock"):
                if os.path.exists(path + suffix):
                    os.unlink(path + suffix)

    def test_classify_error(self):
        self.assertEqual(rb.classify_error(ImportError("x"), "generation"), "dependency")
        self.assertEqual(rb.classify_error(RuntimeError("sdv missing"), "generation",
                                           "sdv_gaussian_copula"), "dependency")
        self.assertEqual(rb.classify_error(ValueError("bad"), "generation", "ctgan"), "training")
        self.assertEqual(rb.classify_error(ValueError("bad"), "evaluation", "ctgan"), "evaluation")
        self.assertEqual(rb.classify_error(TypeError("bad"), "sample_serialization", "ctgan"),
                         "serialization")


class TestSummary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "bench.json")
        cfg = rb.experiment_config((101, 102), (1,))
        self.fp = rb.experiment_fingerprint(cfg)

    def tearDown(self):
        for suffix in ("", ".lock"):
            if os.path.exists(self.path + suffix):
                os.unlink(self.path + suffix)

    def test_custom_split_seeds_and_failure_rates(self):
        rb.ensure_results_file(self.path, rb.experiment_config((101, 102), (1,)), self.fp)
        for split, ks in ((101, 0.02), (102, 0.04)):
            record_run(f"empirical_quantile|split{split}|seed1", _metrics(ks),
                       method="empirical_quantile", seed=1,
                       config={"config_name": "empirical_quantile", "split_seed": split},
                       sample_sha256=f"sha-{split}",
                       extra={"exact_vs_train": 0.2, "exact_vs_test": 0.05,
                              "rule_violations_raw": 0, "rule_violations_post": 0},
                       path=self.path)
        # one persistent failure for another row
        rb.record_failure(self.path, "ctgan:base-300|split101|seed1", "RuntimeError: boom",
                          method="ctgan", seed=1,
                          config={"config_name": "ctgan:base-300", "split_seed": 101},
                          error_type="training")
        s = rb.summarize(self.path)
        row = s["rows"]["empirical_quantile"]
        self.assertEqual(sorted(row["ks_median_by_split"]), ["101", "102"])
        self.assertEqual(row["runs"], 2)
        self.assertEqual(row["planned"], 2)
        c = s["rows"]["ctgan:base-300"]
        self.assertEqual(c["runs"], 0)
        self.assertEqual(c["failures"], 1)
        self.assertEqual(c["completion_rate"], 0.0)
        self.assertEqual(s["n_failures"], 1)
        self.assertIsNone(c["ks"])
        md = rb.summary_markdown(s)
        self.assertIn("| ctgan:base-300 | 0/2 |", md)

    def test_resolved_failure_is_historical_not_unresolved(self):
        rb.ensure_results_file(self.path, rb.experiment_config((101, 102), (1,)), self.fp)
        name = "ctgan:base-300|split101|seed1"
        rb.record_failure(self.path, name, "RuntimeError: first attempt failed", method="ctgan",
                          seed=1, config={"config_name": "ctgan:base-300", "split_seed": 101},
                          error_type="training")
        record_run(name, _metrics(0.2), method="ctgan", seed=1,
                   config={"config_name": "ctgan:base-300", "split_seed": 101},
                   sample_sha256="ok-sha", extra=EXTRA, path=self.path)
        s = rb.summarize(self.path)
        self.assertEqual(s["n_failures_unresolved"], 0)
        self.assertEqual(s["n_failures_historical"], 1)
        row = s["rows"]["ctgan:base-300"]
        self.assertEqual(row["runs"], 1)
        self.assertEqual(row["failures"], 0)
        self.assertEqual(row["failures_historical"], 1)
        self.assertEqual(row["completion_rate"], 0.5)  # 1 of 2 planned cells filled
        v = s["verification"]
        self.assertEqual(v["unresolved_failures"], 0)
        self.assertEqual(v["historical_failures"], 1)
        self.assertFalse(v["all_rows_complete"])
        self.assertTrue(v["unique_cells"])

    def test_duplicate_sample_checksums_flagged(self):
        rb.ensure_results_file(self.path, rb.experiment_config((101, 102), (1,)), self.fp)
        for seed in (1, 2):
            record_run(f"sdv_gaussian_copula|split101|seed{seed}", _metrics(0.1),
                       method="sdv_gaussian_copula", seed=seed,
                       config={"config_name": "sdv_gaussian_copula", "split_seed": 101},
                       sample_sha256="same-checksum",
                       extra={"exact_vs_train": 0.2, "exact_vs_test": 0.05,
                              "rule_violations_raw": 0, "rule_violations_post": 0},
                       path=self.path)
        record_run("empirical_quantile|split101|seed1", _metrics(0.2),
                   method="empirical_quantile", seed=1,
                   config={"config_name": "empirical_quantile", "split_seed": 101},
                   sample_sha256="emp-sha", extra=EXTRA, path=self.path)
        s = rb.summarize(self.path)
        self.assertEqual(len(s["duplicate_sample_checksums"]), 1)
        self.assertIn("duplicate sample checksums", rb.summary_markdown(s))
        self.assertIn("exploratory", rb.summary_markdown(s))
        self.assertIn("vs empirical_quantile", rb.summary_markdown(s))


class TestSdvSeeding(unittest.TestCase):
    def test_same_seed_reproducible_different_seed_differs(self):
        try:
            import sdv  # noqa: F401
        except ImportError:
            self.skipTest("sdv not installed")
        train, _ = rb.split_dataset(42)
        a = rb.sdv_generate(train, 60, 7)
        b = rb.sdv_generate(train, 60, 7)
        c = rb.sdv_generate(train, 60, 13)
        h = lambda d: rb.frame_sha256(d)  # noqa: E731
        self.assertEqual(h(a), h(b))
        self.assertNotEqual(h(a), h(c))


if __name__ == "__main__":
    unittest.main()
