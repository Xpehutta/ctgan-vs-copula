#!/usr/bin/env python3
"""run_benchmark.py — multi-seed, multi-split robustness benchmark (review-7 milestone).

7 methods x 3 shared stratified splits x 5 seeds:
  * CTGAN tuning grid: 4 configurations (base-300, log, log+bs200,
    log+bs200+pac5) — 4 x 3 x 5 = 60 runs;
  * empirical_quantile, strict_gaussian_copula, parametric_lognormal,
    sdv_gaussian_copula, stratified_bootstrap, true_law_sample — 6 x 3 x 5 = 90 runs.

For every split (train 3200 / test 800, stratified on channel, seeds 42/43/44)
the same train/test rows are used by every method. Every generator is evaluated
against the same 800-row test split: KS(amount), TV(channel), mean-cheque drift
per channel, gate pass (KS < KS_MAX, all |drift| < DRIFT_MAX), exact matches vs
train and test. Every generator goes through the same postprocessing
(clip amount >= 0.01, derive is_big).

Results are written after each run to scripts/benchmark_results.json through
runlog.record_run (locked, atomic, resumable): an interrupted run continues where
it stopped. Summary (median/IQR, gate-pass rate, per-split medians, paired
differences) goes to scripts/benchmark_summary.json and .md.

Usage:
  python scripts/run_benchmark.py                 # full 150-run benchmark (resumable)
  python scripts/run_benchmark.py --smoke         # quick validation, separate outputs
"""
import argparse
import json
import os
import time

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar
from scipy.stats import ks_2samp, norm
from sklearn.model_selection import train_test_split

from audit_synth_rules import postprocess, violations
from gates import BIG_THRESHOLD, DRIFT_MAX, KS_MAX, MIN_AMOUNT, passes_gates
from runlog import _write_atomic, frame_sha256, record_run

HERE = os.path.dirname(os.path.abspath(__file__))
N = 4000
P_CHAN = np.array([0.55, 0.30, 0.15])
SPLIT_SEEDS = (42, 43, 44)
SEEDS = (7, 13, 21, 42, 99)
CHANNELS = ("app", "web", "pos")

CTGAN_CONFIGS = {
    "ctgan:base-300": {"epochs": 300},
    "ctgan:log": {"epochs": 300, "log_transform": True},
    "ctgan:log+bs200": {"epochs": 300, "log_transform": True, "batch_size": 200},
    "ctgan:log+bs200+pac5": {"epochs": 300, "log_transform": True, "batch_size": 200, "pac": 5},
}
FAST_METHODS = ("empirical_quantile", "strict_gaussian_copula", "parametric_lognormal",
                "sdv_gaussian_copula", "stratified_bootstrap", "true_law_sample")


# --------------------------------------------------------------------------- data
def make_dataset(seed):
    rng = np.random.default_rng(seed)
    chan = rng.choice(["web", "app", "pos"], N, p=P_CHAN)
    base = np.where(chan == "pos", 400.0, np.where(chan == "app", 25.0, 60.0))
    amount = np.round(rng.lognormal(np.log(base), 0.9), 2)
    df = pd.DataFrame({"amount": amount, "channel": chan,
                       "is_big": (amount > BIG_THRESHOLD).astype(int)})
    return df


def split_dataset(split_seed):
    df = make_dataset(split_seed)
    train, test = train_test_split(df, test_size=0.2, stratify=df["channel"], random_state=split_seed)
    return train.reset_index(drop=True), test.reset_index(drop=True)


# -------------------------------------------------------------------- generators
def emp_quantile(train, n, seed):
    """Empirical-quantile amount + binned P(channel | amount decile)."""
    rng = np.random.default_rng(seed)
    ch = train["channel"].to_numpy()
    a = train["amount"].to_numpy()
    zr = norm.ppf((pd.Series(a).rank(method="first").to_numpy() - 0.5) / len(a))
    edges = np.quantile(zr, np.linspace(0.1, 0.9, 9))
    zb = np.digitize(zr, edges)
    zs = rng.standard_normal(n)
    szb = np.digitize(zs, edges)
    pool_rng = np.random.default_rng(1000 + seed)
    chs = np.array([pool_rng.choice(ch[zb == b]) for b in szb], dtype=object)
    amts = np.round(np.quantile(a, np.clip(norm.cdf(zs), 0, 1)), 2)
    syn = pd.DataFrame({"amount": amts, "channel": chs})
    syn["is_big"] = (syn["amount"] > BIG_THRESHOLD).astype(int)
    return syn


def strict_copula(train, n, seed):
    """Textbook Gaussian copula on (amount, channel) with MLE correlation."""
    a = train["amount"].to_numpy()
    z = norm.ppf((pd.Series(a).rank(method="first").to_numpy() - 0.5) / len(a))
    ch = train["channel"].to_numpy()
    cats = list(CHANNELS)
    p = np.array([(ch == c).mean() for c in cats])
    t1, t2 = norm.ppf(p[0]), norm.ppf(p[0] + p[1])
    codes = pd.Categorical(ch, categories=cats).codes

    def nll(rho):
        m = rho * z
        s = np.sqrt(1 - rho ** 2)
        pc = np.column_stack([norm.cdf((t1 - m) / s),
                              norm.cdf((t2 - m) / s) - norm.cdf((t1 - m) / s),
                              1 - norm.cdf((t2 - m) / s)])
        return -np.log(np.clip(pc[np.arange(len(z)), codes], 1e-300, None)).sum()

    rho = minimize_scalar(nll, bounds=(-0.99, 0.99), method="bounded").x
    rng = np.random.default_rng(seed)
    zs = rng.multivariate_normal([0.0, 0.0], [[1.0, rho], [rho, 1.0]], size=n)
    syn_amt = np.round(np.quantile(a, np.clip(norm.cdf(zs[:, 0]), 0, 1)), 2)
    syn_ch = np.where(zs[:, 1] <= t1, "app", np.where(zs[:, 1] <= t2, "web", "pos"))
    syn = pd.DataFrame({"amount": syn_amt, "channel": syn_ch})
    syn["is_big"] = (syn["amount"] > BIG_THRESHOLD).astype(int)
    return syn


def parametric_lognormal(train, n, seed):
    """Per-channel lognormal marginals; channel frequencies from train."""
    rng = np.random.default_rng(seed)
    probs = train["channel"].value_counts(normalize=True).reindex(list(CHANNELS)).fillna(0).to_numpy()
    counts = rng.multinomial(n, probs)
    parts = []
    for c, k in zip(CHANNELS, counts):
        if k == 0:
            continue
        x = train.loc[train["channel"] == c, "amount"]
        mu, sd = np.log(x).mean(), np.log(x).std(ddof=1)
        parts.append(pd.DataFrame({"amount": np.round(rng.lognormal(mu, sd, k), 2), "channel": c}))
    syn = pd.concat(parts, ignore_index=True)
    if len(syn) < n:  # multinomial can only round, but guard anyway
        syn = syn.sample(n, replace=True, random_state=seed).reset_index(drop=True)
    syn["is_big"] = (syn["amount"] > BIG_THRESHOLD).astype(int)
    return syn.sample(frac=1, random_state=seed).reset_index(drop=True)


def stratified_bootstrap(train, n, seed):
    """Resample rows with replacement within each channel (stratified)."""
    rng = np.random.default_rng(seed)
    probs = train["channel"].value_counts(normalize=True).reindex(list(CHANNELS)).fillna(0).to_numpy()
    counts = rng.multinomial(n, probs)
    parts = []
    for c, k in zip(CHANNELS, counts):
        if k == 0:
            continue
        x = train.loc[train["channel"] == c, "amount"].to_numpy()
        idx = rng.integers(0, len(x), size=k)
        parts.append(pd.DataFrame({"amount": x[idx], "channel": c}))
    syn = pd.concat(parts, ignore_index=True)
    if len(syn) < n:
        syn = syn.sample(n, replace=True, random_state=seed).reset_index(drop=True)
    syn["is_big"] = (syn["amount"] > BIG_THRESHOLD).astype(int)
    return syn.sample(frac=1, random_state=seed).reset_index(drop=True)


def true_law(n, split_seed, seed):
    """Independent draw from the generative law (sampling-noise reference)."""
    rng = np.random.default_rng(5000 + split_seed * 100 + seed)
    chan = rng.choice(["web", "app", "pos"], n, p=P_CHAN)
    base = np.where(chan == "pos", 400.0, np.where(chan == "app", 25.0, 60.0))
    amount = np.round(rng.lognormal(np.log(base), 0.9), 2)
    return pd.DataFrame({"amount": amount, "channel": chan,
                         "is_big": (amount > BIG_THRESHOLD).astype(int)})


def ctgan_generate(train, n, seed, cfg):
    from ctgan import CTGAN
    import torch

    np.random.seed(seed)
    torch.manual_seed(seed)
    tr = train.copy()
    use_log = bool(cfg.get("log_transform"))
    if use_log:
        tr["amount"] = np.log1p(tr["amount"])
    kw = {"epochs": int(cfg.get("epochs", 300)), "enable_gpu": False, "verbose": False}
    if "batch_size" in cfg:
        kw["batch_size"] = int(cfg["batch_size"])
    if "pac" in cfg:
        kw["pac"] = int(cfg["pac"])
    m = CTGAN(**kw)
    m.fit(tr, ["channel", "is_big"])
    s = m.sample(n)
    if use_log:
        s["amount"] = np.expm1(s["amount"]).clip(lower=0).round(2)
    return s


_SDV_READY = None


def sdv_generate(train, n, seed):
    """SDV GaussianCopulaSynthesizer (separate dependency; skipped if missing)."""
    global _SDV_READY
    if _SDV_READY is None:
        try:
            from sdv.single_table import GaussianCopulaSynthesizer  # noqa: F401
            _SDV_READY = True
        except Exception as exc:  # pragma: no cover - environment dependent
            print("WARNING: sdv unavailable:", exc, flush=True)
            _SDV_READY = False
    if not _SDV_READY:
        raise RuntimeError("sdv is not installed in this environment")

    from sdv.single_table import GaussianCopulaSynthesizer

    np.random.seed(seed)  # sample() draws from NumPy's global RNG in SDV
    try:
        # SDV 2.x unified metadata: one table, fit/sample take a dict of dataframes
        from sdv.metadata import Metadata
        metadata = Metadata.detect_from_dataframes({"transactions": train})
        model = GaussianCopulaSynthesizer(metadata)
        model.fit({"transactions": train})
        out = model.sample(num_rows=n)
        return out["transactions"].reset_index(drop=True) if isinstance(out, dict) else out
    except ImportError:
        # SDV 1.x API
        from sdv.metadata import SingleTableMetadata
        from sdv.single_table import GaussianCopulaSynthesizer
        metadata = SingleTableMetadata()
        metadata.detect_from_dataframe(data=train)
        model = GaussianCopulaSynthesizer(metadata)
        model.fit(train)
        return model.sample(num_rows=n)


# -------------------------------------------------------------------- evaluation
def tv_distance(a, b):
    va, vb = pd.Series(a).value_counts(normalize=True), pd.Series(b).value_counts(normalize=True)
    idx = va.index.union(vb.index)
    return float(0.5 * (va.reindex(idx, fill_value=0) - vb.reindex(idx, fill_value=0)).abs().sum())


def evaluate(syn, test, train):
    syn = postprocess(syn)  # identical rules for every generator
    ks = float(ks_2samp(test["amount"], syn["amount"]).statistic)
    tvc = tv_distance(test["channel"], syn["channel"])
    drift = {}
    for c in CHANNELS:
        mr = test.loc[test["channel"] == c, "amount"].mean()
        sub = syn.loc[syn["channel"] == c, "amount"]
        drift[c] = float(sub.mean() / mr - 1) if len(sub) else float("nan")
    gate_ok = all(np.isfinite(list(drift.values()))) and passes_gates(ks, drift)
    return {
        "ks": round(ks, 4),
        "tv_chan": round(tvc, 4),
        "drift": {k: round(v, 4) for k, v in drift.items()},
        "gate_pass": bool(gate_ok),
        "exact_vs_train": round(float(np.isin(syn["amount"].to_numpy(), train["amount"].to_numpy()).mean()), 4),
        "exact_vs_test": round(float(np.isin(syn["amount"].to_numpy(), test["amount"].to_numpy()).mean()), 4),
        "rule_violations": violations(syn)["any_rule_violation"],
    }


# ----------------------------------------------------------------------- summary
def summarize(results_path):
    with open(results_path, encoding="utf-8") as f:
        data = json.load(f)
    runs = data["runs"]

    def row_key(r):
        return r.get("config_name") or r.get("method", "?")

    def groups():
        keys = []
        for r in runs:
            k = row_key(r)
            if k not in keys:
                keys.append(k)
        return keys

    def med_iqr(values):
        values = np.asarray(values, dtype=float)
        return {"n": int(len(values)), "median": round(float(np.median(values)), 4),
                "q1": round(float(np.quantile(values, 0.25)), 4),
                "q3": round(float(np.quantile(values, 0.75)), 4)}

    summary = {"rows": {}, "paired_differences": [], "n_runs": len(runs),
               "thresholds": {"KS_MAX": KS_MAX, "DRIFT_MAX": DRIFT_MAX}}
    by_row = {}
    for k in groups():
        rs = [r for r in runs if row_key(r) == k]
        by_row[k] = rs
        max_abs_drift = [max(abs(r["drift"][c]) for c in CHANNELS) for r in rs]
        per_split = {}
        for s in SPLIT_SEEDS:
            sub = [r["ks"] for r in rs if r.get("split_seed") == s]
            if sub:
                per_split[str(s)] = round(float(np.median(sub)), 4)
        summary["rows"][k] = {
            "method": rs[0].get("method"),
            "config": rs[0].get("config_name") or rs[0].get("method"),
            "runs": len(rs),
            "ks": med_iqr([r["ks"] for r in rs]),
            "web_drift": med_iqr([r["drift"]["web"] for r in rs]),
            "max_abs_drift": med_iqr(max_abs_drift),
            "gate_pass_rate": round(float(np.mean([r["gate_pass"] for r in rs])), 3),
            "exact_vs_train": med_iqr([r["exact_vs_train"] for r in rs]),
            "ks_median_by_split": per_split,
        }

    # paired differences on identical (split, seed) cells, each row vs a reference
    keys = list(by_row)
    reference = "empirical_quantile" if "empirical_quantile" in by_row else keys[0]
    ref_index = {(r.get("split_seed"), r.get("seed")): r for r in by_row[reference]}
    for other in keys:
        if other == reference:
            continue
        other_index = {(r.get("split_seed"), r.get("seed")): r for r in by_row[other]}
        cells = sorted(set(ref_index) & set(other_index))
        if not cells:
            continue
        dks = [other_index[c]["ks"] - ref_index[c]["ks"] for c in cells]
        dmax = []
        for c in cells:
            do = max(abs(other_index[c]["drift"][ch]) for ch in CHANNELS)
            dr = max(abs(ref_index[c]["drift"][ch]) for ch in CHANNELS)
            dmax.append(do - dr)
        summary["paired_differences"].append({
            "row": other, "reference": reference, "cells": len(cells),
            "median_ks_diff": round(float(np.median(dks)), 4),
            "median_max_abs_drift_diff": round(float(np.median(dmax)), 4),
        })
    return summary


def summary_markdown(summary):
    lines = ["| method | runs | KS median [Q1-Q3] | web drift median [Q1-Q3] | gate pass | exact vs train |",
             "|---|---|---|---|---|---|"]
    for k, r in summary["rows"].items():
        ks, wd, ex = r["ks"], r["web_drift"], r["exact_vs_train"]
        lines.append(f"| {k} | {r['runs']} | {ks['median']:.4f} [{ks['q1']:.4f}-{ks['q3']:.4f}] | "
                     f"{wd['median']:+.3f} [{wd['q1']:+.3f}-{wd['q3']:+.3f}] | {r['gate_pass_rate']:.0%} | "
                     f"{ex['median']:.3f} |")
    lines.append("")
    lines.append("Paired differences (median over identical split x seed cells), vs empirical_quantile:")
    lines.append("")
    lines.append("| row | cells | median KS diff | median abs-max-drift diff |")
    lines.append("|---|---|---|---|")
    for p in summary["paired_differences"]:
        lines.append(f"| {p['row']} | {p['cells']} | {p['median_ks_diff']:+.4f} | "
                     f"{p['median_max_abs_drift_diff']:+.3f} |")
    return "\n".join(lines) + "\n"


# -------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true",
                    help="quick validation: 1 split, 1 seed, 2 CTGAN epochs, separate output files")
    ap.add_argument("--out", default=None)
    ap.add_argument("--summary", default=None)
    ap.add_argument("--split-seeds", default=None, help="comma-separated override")
    ap.add_argument("--seeds", default=None, help="comma-separated override")
    args = ap.parse_args()

    if args.smoke:
        out = os.path.join(HERE, "benchmark_smoke_results.json")
        sum_path = os.path.join(HERE, "benchmark_smoke_summary.json")
        split_seeds, seeds = (42,), (7,)
        epochs_override = 2
    else:
        out = args.out or os.path.join(HERE, "benchmark_results.json")
        sum_path = args.summary or os.path.join(HERE, "benchmark_summary.json")
        split_seeds = tuple(int(x) for x in args.split_seeds.split(",")) if args.split_seeds else SPLIT_SEEDS
        seeds = tuple(int(x) for x in args.seeds.split(",")) if args.seeds else SEEDS
        epochs_override = None

    if not os.path.exists(out):
        _write_atomic(out, {"schema": "ctgan-vs-copula/benchmark_results/v1",
                            "note": "per-run metrics; written by scripts/run_benchmark.py via runlog.record_run",
                            "thresholds": {"KS_MAX": KS_MAX, "DRIFT_MAX": DRIFT_MAX},
                            "runs": []})
    with open(out, encoding="utf-8") as f:
        existing = {(r.get("config_name") or r.get("method"), r.get("split_seed"), r.get("seed"))
                    for r in json.load(f)["runs"]}

    # build the run plan: fast methods first, CTGAN grid last (longest first? no: keep resume-friendly)
    plan = []
    for split_seed in split_seeds:
        for method in FAST_METHODS:
            for seed in seeds:
                plan.append((split_seed, method, None, seed))
    for split_seed in split_seeds:
        for cfg_name, cfg in CTGAN_CONFIGS.items():
            for seed in seeds:
                plan.append((split_seed, "ctgan", (cfg_name, cfg), seed))

    total = len(plan)
    print(f"benchmark plan: {total} runs, existing {len(existing)}, out={out}", flush=True)
    n_done = 0
    for split_seed, method, cfg, seed in plan:
        cfg_name, cfg_dict = (cfg if cfg else (None, None))
        key = (cfg_name or method, split_seed, seed)
        if key in existing:
            continue
        train, test = split_dataset(split_seed)
        n = len(test)
        t0 = time.time()
        seed_used = seed
        try:
            if method == "empirical_quantile":
                syn = emp_quantile(train, n, seed)
            elif method == "strict_gaussian_copula":
                syn = strict_copula(train, n, seed)
            elif method == "parametric_lognormal":
                syn = parametric_lognormal(train, n, seed)
            elif method == "sdv_gaussian_copula":
                syn = sdv_generate(train, n, seed)
            elif method == "stratified_bootstrap":
                syn = stratified_bootstrap(train, n, seed)
            elif method == "true_law_sample":
                syn = true_law(n, split_seed, seed)
            else:
                cfg_eff = dict(cfg_dict)
                if epochs_override is not None:
                    cfg_eff["epochs"] = epochs_override
                syn = ctgan_generate(train, n, seed, cfg_eff)
        except RuntimeError as exc:
            print(f"SKIP {cfg_name or method} split{split_seed} seed{seed}: {exc}", flush=True)
            continue
        metrics = evaluate(syn, test, train)
        duration = time.time() - t0
        entry = record_run(
            f"{cfg_name or method}|split{split_seed}|seed{seed}", metrics,
            method=method, seed=seed,
            config={"config_name": cfg_name or method, "split_seed": split_seed,
                    "n_train": len(train), "n_test": len(test),
                    "duration_s": round(duration, 1)},
            sample_sha256=frame_sha256(syn),
            extra={"exact_vs_train": metrics["exact_vs_train"],
                   "exact_vs_test": metrics["exact_vs_test"],
                   "rule_violations": metrics["rule_violations"]},
            source="scripts/run_benchmark.py", path=out,
        )
        existing.add(key)
        n_done += 1
        print(f"[{len(existing)}/{total}] {cfg_name or method} split={split_seed} seed={seed} "
              f"KS={metrics['ks']:.3f} gate={'PASS' if metrics['gate_pass'] else 'fail'} {duration:.1f}s",
              flush=True)

    if existing:
        summary = summarize(out)
        summary["completed_runs"] = len(existing)
        summary["planned_runs"] = total
        _write_atomic(sum_path, summary)
        md = summary_markdown(summary)
        md_path = sum_path.replace(".json", ".md")
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(md)
        print("\n" + md, flush=True)
        print("summary saved:", sum_path, md_path, flush=True)
    else:
        print("no runs recorded; summary skipped", flush=True)


if __name__ == "__main__":
    main()
