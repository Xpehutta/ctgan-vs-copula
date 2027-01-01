#!/usr/bin/env python3
"""audit_synth_rules.py — business-rule audit of a saved synthetic CSV.

The demo's quality gates measured only marginals (KS) and channel drift; they
never checked that the generated rows obey the schema's own rules
(review 2027-01-01). This script measures, on scripts/synth_transactions.csv:

  * negative amounts;
  * is_big inconsistent with amount > 200 (both directions);
  * KS / channel drift before and after a declared postprocessing step
    (clip amount to >= 0.01, re-derive is_big);
  * exact-match share of amounts vs an independent sample from the true law.

Usage: python scripts/audit_synth_rules.py [--csv path] [--json path]
"""
import argparse
import json
import os

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp

from gates import BIG_THRESHOLD, DRIFT_MAX, KS_MAX, MIN_AMOUNT, passes_gates

N = 4000
P_CHAN = np.array([0.55, 0.30, 0.15])
HERE = os.path.dirname(os.path.abspath(__file__))


def true_real():
    np.random.seed(42)
    channel = np.random.choice(["web", "app", "pos"], N, p=P_CHAN)
    base = np.where(channel == "pos", 400.0, np.where(channel == "app", 25.0, 60.0))
    amount = np.round(np.random.lognormal(np.log(base), 0.9), 2)
    return pd.DataFrame({"amount": amount, "channel": channel})


def violations(s):
    amt = s["amount"].to_numpy(float)
    big = s["is_big"].to_numpy(int)
    small_flagged_big = int(((amt <= BIG_THRESHOLD) & (big == 1)).sum())
    big_flagged_small = int(((amt > BIG_THRESHOLD) & (big == 0)).sum())
    n = len(s)
    return {
        "rows": n,
        "negative_amount": int((amt < 0).sum()),
        "negative_amount_pct": round(100.0 * (amt < 0).mean(), 2),
        "is_big_mismatch": small_flagged_big + big_flagged_small,
        "is_big_mismatch_pct": round(100.0 * (small_flagged_big + big_flagged_small) / n, 2),
        "small_flagged_big": small_flagged_big,
        "big_flagged_small": big_flagged_small,
        "any_rule_violation": int(((amt < 0) | ((amt > BIG_THRESHOLD) != (big == 1))).sum()),
    }


def postprocess(s):
    out = s.copy()
    out["amount"] = out["amount"].clip(lower=MIN_AMOUNT).round(2)
    out["is_big"] = (out["amount"] > BIG_THRESHOLD).astype(int)
    return out


def metrics(real, syn):
    ks = float(ks_2samp(real["amount"], syn["amount"]).statistic)
    drifts = {}
    for c in ("web", "app", "pos"):
        mr = real.loc[real["channel"] == c, "amount"].mean()
        sub = syn.loc[syn["channel"] == c, "amount"]
        drifts[c] = float(sub.mean() / mr - 1) if len(sub) else float("nan")
    return {"ks": round(ks, 4), "drift": {k: round(v, 4) for k, v in drifts.items()},
            "gate_pass": passes_gates(ks, drifts)}


def exact_match_baseline(real, repeats=20):
    shares = []
    for seed in range(repeats):
        rng = np.random.default_rng(100 + seed)
        chan = rng.choice(["web", "app", "pos"], len(real), p=P_CHAN)
        base = np.where(chan == "pos", 400.0, np.where(chan == "app", 25.0, 60.0))
        amt = np.round(rng.lognormal(np.log(base), 0.9), 2)
        shares.append(float(np.isin(amt, real["amount"].to_numpy()).mean()))
    return {"mean": round(float(np.mean(shares)), 4),
            "min": round(float(np.min(shares)), 4), "max": round(float(np.max(shares)), 4)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=os.path.join(HERE, "synth_transactions.csv"))
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    real = true_real()
    raw = pd.read_csv(args.csv)
    fixed = postprocess(raw)

    res = {
        "csv": os.path.relpath(args.csv),
        "thresholds": {"KS_MAX": KS_MAX, "DRIFT_MAX": DRIFT_MAX,
                       "BIG_THRESHOLD": BIG_THRESHOLD, "MIN_AMOUNT": MIN_AMOUNT},
        "raw_violations": violations(raw),
        "raw_metrics": metrics(real, raw),
        "postprocessed_violations": violations(fixed),
        "postprocessed_metrics": metrics(real, fixed),
        "exact_match_vs_real": round(float(np.isin(raw["amount"], real["amount"]).mean()), 4),
        "exact_match_independent_baseline": exact_match_baseline(real),
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
        print("saved:", args.json)


if __name__ == "__main__":
    main()
