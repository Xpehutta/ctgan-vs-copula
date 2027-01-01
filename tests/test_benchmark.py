#!/usr/bin/env python3
"""Regression tests for the robustness benchmark harness (review 2027-01-01).

Run:  ~/opt/ctgan-venv/bin/python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import run_benchmark as rb  # noqa: E402
from runlog import _write_atomic, record_run  # noqa: E402

EXTRA = {"exact_vs_train": 0.2, "exact_vs_test": 0.05,
         "rule_violations_raw": 0, "rule_violations_post": 0}


def _metrics(ks=0.1):
    drift = {"web": 0.05, "app": 0.0, "pos": -0.05}
    gate = bool(ks < 0.05 and all(abs(v) < 0.2 for v in drift.values()))
    return {"ks": ks, "tv_chan": 0.01, "drift": drift, "gate_pass": gate}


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
            self.assertEqual(data["migration"]["original_fingerprint"], legacy_fp)
            self.assertEqual(data["migration"]["from_version"], 1)
            self.assertEqual(data["migration"]["to_version"], 2)
            self.assertEqual(data["migration"]["dependency_source"], "migration_environment")
            _, changed2 = rb.migrate_results_file(path)
            self.assertFalse(changed2)
        finally:
            for suffix in ("", ".lock"):
                if os.path.exists(path + suffix):
                    os.unlink(path + suffix)

    def test_canonical_ks_normalizes_boundary(self):
        import numpy as np
        real = np.ones(800)
        synth = np.concatenate([np.zeros(40), np.ones(760)])
        self.assertEqual(rb.canonical_ks(real, synth), 0.05)
        self.assertFalse(rb.canonical_ks(real, synth) < rb.KS_MAX)
        self.assertAlmostEqual(rb.canonical_ks(real[:100], synth), 0.05, places=3)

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
        self.assertIn("2 dataset(s)", rb.summary_markdown(s))
        self.assertIn("4 ordered bootstrap draws", rb.summary_markdown(s))
        self.assertIn("3 multiplicity pattern(s)", rb.summary_markdown(s))


class TestPublicationVerification(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "bench.json")
        self.cfg = rb.experiment_config((101,), (1,))
        self.fp = rb.experiment_fingerprint(self.cfg)
        rb.ensure_results_file(self.path, self.cfg, self.fp)
        self.rows = list(self.cfg["fast_methods"]) + list(self.cfg["configs"])

    def tearDown(self):
        for suffix in ("", ".lock"):
            if os.path.exists(self.path + suffix):
                os.unlink(self.path + suffix)

    def _add(self, name, *, seed=1, sample_sha=None, extra=None, ks=0.1, drift=None):
        dr = drift if drift is not None else {"web": 0.05, "app": 0.0, "pos": -0.05}
        gate = bool(ks < 0.05 and all(abs(v) < 0.2 for v in dr.values()))
        metrics = {"ks": ks, "tv_chan": 0.01, "drift": dr, "gate_pass": gate}
        if sample_sha is None:
            sample_sha = f"sha-{name}-{seed}"
        if extra is None:
            extra = dict(EXTRA)
        method = "ctgan" if name.startswith("ctgan:") else name
        record_run(f"{name}|split101|seed{seed}", metrics, method=method, seed=seed,
                   config={"config_name": name, "split_seed": 101},
                   sample_sha256=sample_sha, extra=extra, path=self.path)

    def _populate(self, skip=()):
        for name in self.rows:
            if name not in skip:
                self._add(name)

    def _summary(self):
        s = rb.summarize(self.path)
        s["completed_runs"] = s["verification"]["cells_recorded"]
        return s

    def test_all_valid_runs_pass(self):
        self._populate()
        s = self._summary()
        v = s["verification"]
        self.assertTrue(v["complete_cells"])
        self.assertEqual(v["expected_cells"], 10)
        self.assertEqual(v["cells_recorded"], 10)
        self.assertEqual(v["invalid_runs"], [])
        self.assertEqual(v["missing_cells"], [])
        self.assertTrue(rb.publishable(s))

    def test_only_fast_methods_fail(self):
        for name in self.cfg["fast_methods"]:
            self._add(name)
        s = self._summary()
        v = s["verification"]
        self.assertFalse(v["complete_cells"])
        self.assertEqual(v["cells_recorded"], 6)
        self.assertEqual(len(v["missing_cells"]), 4)
        self.assertFalse(rb.publishable(s))

    def test_empty_results_fail(self):
        s = self._summary()
        self.assertFalse(s["verification"]["complete_cells"])
        self.assertEqual(len(s["verification"]["missing_cells"]), 10)
        self.assertFalse(rb.publishable(s))

    def test_one_config_missing(self):
        self._populate(skip=("ctgan:log+bs200+pac5",))
        s = self._summary()
        self.assertFalse(s["verification"]["complete_cells"])
        self.assertEqual(s["verification"]["missing_cells"], [["ctgan:log+bs200+pac5", 101, 1]])
        self.assertFalse(rb.publishable(s))

    def test_unexpected_seed_replacing_expected(self):
        self._populate(skip=("empirical_quantile",))
        self._add("empirical_quantile", seed=2)
        s = self._summary()
        v = s["verification"]
        self.assertFalse(v["complete_cells"])
        self.assertEqual(v["missing_cells"], [["empirical_quantile", 101, 1]])
        self.assertEqual(v["unexpected_cells"], [["empirical_quantile", 101, 2]])
        self.assertFalse(rb.publishable(s))

    def test_missing_sample_checksum_fails(self):
        self._populate()
        self._add("empirical_quantile", sample_sha="")
        s = self._summary()
        self.assertTrue(s["verification"]["complete_cells"])
        self.assertEqual([x["name"] for x in s["verification"]["invalid_runs"]],
                         ["empirical_quantile|split101|seed1"])
        self.assertIn("sample_sha256", s["verification"]["invalid_runs"][0]["problems"])
        self.assertFalse(rb.publishable(s))

    def test_missing_post_violation_count_fails(self):
        self._populate()
        extra = dict(EXTRA)
        extra.pop("rule_violations_post")
        self._add("empirical_quantile", extra=extra)
        s = self._summary()
        self.assertIn("rule_violations_post", s["verification"]["invalid_runs"][0]["problems"])
        self.assertFalse(rb.publishable(s))

    def test_nonfinite_metrics_fail(self):
        self._populate()
        self._add("empirical_quantile", ks=float("nan"))
        s = self._summary()
        self.assertIn("ks", s["verification"]["invalid_runs"][0]["problems"])
        self._add("empirical_quantile", drift={"web": float("inf"), "app": 0.0, "pos": -0.05})
        s = self._summary()
        self.assertIn("drift.web", s["verification"]["invalid_runs"][0]["problems"])
        self.assertFalse(rb.publishable(s))

    def test_gate_inputs_survive_evaluation_and_storage(self):
        self._populate(skip=("empirical_quantile",))
        test = pd.DataFrame({
            "amount": [250.0] + [10.0] * 42,
            "channel": ["web"] + ["pos", "app"] * 21,
            "is_big": [1] + [0] * 42,
        })
        syn = test.copy()
        syn.loc[0, "amount"] = 299.99  # drift 0.19996 rounds to the strict cutoff
        metrics = rb.evaluate(syn, test, test)
        self.assertTrue(metrics["gate_pass"])
        record_run("empirical_quantile|split101|seed1", metrics, method="empirical_quantile",
                   seed=1, config={"config_name": "empirical_quantile", "split_seed": 101},
                   sample_sha256=rb.frame_sha256(syn), extra=EXTRA, path=self.path)
        with open(self.path, encoding="utf-8") as f:
            row = json.load(f)["runs"][-1]
        self.assertEqual(row["ks"], 1 / 43)
        self.assertEqual(row["drift"]["web"], 299.99 / 250 - 1)
        self.assertTrue(rb.publishable(self._summary()))

    def test_gate_mismatch_blocks_publication(self):
        self._populate()
        drift = {"web": 0.05, "app": 0.0, "pos": -0.05}
        metrics = {"ks": 0.02, "tv_chan": 0.01, "drift": drift, "gate_pass": False}
        record_run("empirical_quantile|split101|seed1", metrics, method="empirical_quantile",
                   seed=1, config={"config_name": "empirical_quantile", "split_seed": 101},
                   sample_sha256="sha-empirical_quantile-1", extra=EXTRA, path=self.path)
        s = self._summary()
        self.assertEqual(len(s["verification"]["gate_mismatches"]), 1)
        self.assertEqual(s["verification"]["gate_mismatches"][0]["name"],
                         "empirical_quantile|split101|seed1")
        self.assertFalse(rb.publishable(s))

    def test_failed_attempt_then_retry_passes(self):
        rb.record_failure(self.path, "empirical_quantile|split101|seed1", "RuntimeError: boom",
                          method="empirical_quantile", seed=1,
                          config={"config_name": "empirical_quantile", "split_seed": 101})
        self._populate()
        s = self._summary()
        self.assertTrue(s["verification"]["complete_cells"])
        self.assertEqual(s["verification"]["unresolved_failures"], 0)
        self.assertEqual(s["verification"]["historical_failures"], 1)
        self.assertTrue(rb.publishable(s))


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
