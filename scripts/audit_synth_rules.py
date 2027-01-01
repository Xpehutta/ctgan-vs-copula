#!/usr/bin/env python3
"""audit_synth_rules.py — business-rule audit of a saved synthetic CSV.

The demo's quality gates measured only marginals (KS) and channel drift; they
never checked that the generated rows obey the schema's own rules
(review 2027-01-01). This script measures, on scripts/synth_transactions.csv:

  * invalid amounts: non-finite, negative, zero or below MIN_AMOUNT;
  * is_big inconsistent with amount > BIG_THRESHOLD (both directions), and
    is_big values other than 0/1;
  * KS / channel drift before and after a declared postprocessing step
    (clip amount to >= 0.01, re-derive is_big);
  * exact-match share of amounts at the same monetary precision: raw sample
    (full float precision) vs postprocessed sample (rounded to kopecks),
    next to an independent sample from the true law.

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
    """Count business-rule violations.

    Amount rule: finite and >= MIN_AMOUNT (0.01) — zero and negative are invalid.
    Flag rule: is_big must be exactly 0 or 1, and must equal (amount > BIG_THRESHOLD).
    """
    n = len(s)
    amt = pd.to_numeric(s["amount"], errors="coerce").to_numpy(float)
    big_num = pd.to_numeric(s["is_big"], errors="coerce")

    invalid_amount = ~np.isfinite(amt) | (amt < MIN_AMOUNT)
    bad_flag_value = ~big_num.isin([0, 1])
    valid_flag = ~bad_flag_value
    # .where() replaces NaN and ±inf before the integer cast (review 2027-01-01:
    # astype(int) raises on inf, hiding the audit result)
    big = big_num.where(valid_flag, -1).astype(int).to_numpy()

    small_flagged_big = int((valid_flag & (amt <= BIG_THRESHOLD) & (big == 1)).sum())
    big_flagged_small = int((valid_flag & (amt > BIG_THRESHOLD) & (big == 0)).sum())
    mismatch = valid_flag & (big != (amt > BIG_THRESHOLD).astype(int))
    any_violation = invalid_amount | bad_flag_value | mismatch

    return {
        "rows": n,
        "invalid_amount": int(invalid_amount.sum()),
        "invalid_amount_pct": round(100.0 * float(invalid_amount.mean()), 2),
        "negative_amount": int((np.isfinite(amt) & (amt < 0)).sum()),
        "zero_amount": int((amt == 0).sum()),
        "bad_is_big_value": int(bad_flag_value.sum()),
        "is_big_mismatch": small_flagged_big + big_flagged_small,
        "is_big_mismatch_pct": round(100.0 * (small_flagged_big + big_flagged_small) / n, 2),
        "small_flagged_big": small_flagged_big,
        "big_flagged_small": big_flagged_small,
        "any_rule_violation": int(any_violation.sum()),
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


def exact_match(syn, real):
    mask = np.isin(syn["amount"].to_numpy(), real["amount"].to_numpy())
    share = float(mask.mean())
    return {"rows": int(mask.sum()), "share": round(share, 5), "pct": round(100.0 * share, 3)}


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
        # exact-match depends on monetary precision: raw floats vs kopecks after postprocessing
        "raw_exact_match_vs_real": exact_match(raw, real),
        "postprocessed_exact_match_vs_real": exact_match(fixed, real),
        "exact_match_independent_baseline": exact_match_baseline(real),
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
        print("saved:", args.json)


if __name__ == "__main__":
    main()
