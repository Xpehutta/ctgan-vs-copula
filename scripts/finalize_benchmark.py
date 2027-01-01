#!/usr/bin/env python3
"""finalize_benchmark.py — migrate results, recompute summary, verify publication checks.

Steps:
  1. migrate_results_file(): upgrade legacy fingerprint metadata (no retraining);
  2. summarize() + summary_markdown() written to benchmark_summary.json / .md;
  3. verification checks required before publication (review 2027-01-01):
     unique cells, all rows complete, no unresolved failures, no duplicate sample
     checksums, zero postprocessing violations, paired comparisons over all cells.
Exit code 0 only if every check passes.
"""
import argparse
import json
import os
import sys

import run_benchmark as rb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=os.path.join(rb.HERE, "benchmark_results.json"))
    ap.add_argument("--summary", default=os.path.join(rb.HERE, "benchmark_summary.json"))
    args = ap.parse_args()

    data, migrated = rb.migrate_results_file(args.results)
    print("migration:", ("upgraded -> " + data["experiment_fingerprint"][:12]) if migrated
          else "already current", flush=True)

    summary = rb.summarize(args.results)
    summary["completed_runs"] = len(data.get("runs", []))
    planned_per_row = summary["verification"].get("planned_per_row") or 0
    summary["planned_runs"] = planned_per_row * len(summary["rows"])
    rb._write_atomic(args.summary, summary)
    md = rb.summary_markdown(summary)
    md_path = rb.summary_md_path(args.summary)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    print(md, flush=True)

    v = summary["verification"]
    checks = {
        "unique_cells": v["unique_cells"],
        "cells_recorded": v["cells_recorded"],
        "planned_cells": (summary["planned_runs"]),
        "all_rows_complete": v["all_rows_complete"],
        "unresolved_failures": v["unresolved_failures"],
        "duplicate_checksum_groups": v["duplicate_checksum_groups"],
        "post_violations_total": v["post_violations_total"],
        "paired_all_complete": v["paired_all_complete"],
    }
    ok = bool(v["unique_cells"] and v["all_rows_complete"] and v["unresolved_failures"] == 0
              and v["duplicate_checksum_groups"] == 0 and v["post_violations_total"] == 0
              and v["paired_all_complete"] and summary["completed_runs"] == summary["planned_runs"])
    print("VERIFICATION:", json.dumps(checks, sort_keys=True), flush=True)
    print("VERIFICATION_OK" if ok else "VERIFICATION_FAILED", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
