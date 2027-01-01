"""Regression coverage for the FSL-DM CSV generator."""
import csv
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fsldm.synthetic.generate_synthetic import generate


class TestSynthetic(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "data"
        self.args = SimpleNamespace(persons=6, orgs=0, locations=1, arrangements=1,
                                    events=1, seed=42, out=self.out)

    def rows(self, name):
        with (self.out / (name + ".csv")).open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def test_small_population_and_inclusive_utc_campaign_dates(self):
        report = generate(self.args)
        campaigns = self.rows("campaign")
        responses = self.rows("campaign_party")
        pairs = {(r["campaign_id"], r["party_id"]) for r in responses}
        self.assertEqual(len(responses), 48)
        self.assertEqual(len(pairs), 48)
        times = set()
        for r in responses:
            campaign = campaigns[int(r["campaign_id"]) - 1]
            stamp = dt.datetime.fromisoformat(r["responded_at"])
            self.assertEqual(stamp.utcoffset(), dt.timedelta(0))
            self.assertLessEqual(campaign["start_date"], stamp.date().isoformat())
            self.assertLessEqual(stamp.date().isoformat(), campaign["end_date"])
            times.add(stamp.time())
        self.assertGreater(len(times), 1)
        self.assertEqual(report, generate(self.args))

    def test_single_event_with_no_organizations(self):
        report = generate(self.args)
        self.assertEqual(self.rows("organization"), [])
        self.assertIn(self.rows("arrangement")[0]["status"], ("OPEN", "BLOCKED"))
        self.assertEqual(self.rows("event")[0]["arrangement_id"], "1")
        self.assertFalse(report["quality_gate"]["gate_pass"])
        self.assertIn(None, report["quality_gate"]["drift"].values())
        json.dumps(report, allow_nan=False)

    def test_invalid_sizes_fail_before_writing(self):
        for key in ("persons", "locations", "arrangements", "events", "orgs", "seed"):
            with self.subTest(key=key):
                args = vars(self.args).copy()
                args[key] = -1 if key in ("orgs", "seed") else 0
                with self.assertRaisesRegex(ValueError, "--" + key):
                    generate(SimpleNamespace(**args))
                self.assertFalse(self.out.exists())
