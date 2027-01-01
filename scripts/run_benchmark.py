#!/usr/bin/env python3
"""run_benchmark.py — multi-seed robustness benchmark (review-7 milestone, review-8 fixes).

Design: 3 independent 4000-row datasets (dataset seeds 42/43/44), each with one
stratified 80/20 split (train 3200 / test 800). Every method is evaluated on the
same dataset/split pairs; method seeds are 7/13/21/42/99.

Methods (150 runs):
  * CTGAN tuning grid: 4 configurations (base-300, log, log+bs200,
    log+bs200+pac5) — 4 x 3 x 5 = 60 runs;
  * empirical_quantile, strict_gaussian_copula, parametric_lognormal,
    sdv_gaussian_copula, stratified_bootstrap, true_law_sample — 6 x 3 x 5 = 90 runs.

Every generator is postprocessed identically (amount >= 0.01, is_big derived);
business-rule violations are recorded BEFORE and AFTER postprocessing.

Results are written per run through runlog.record_run (locked, atomic) into
scripts/benchmark_results.json. The results file carries an experiment
fingerprint (dataset version, configs, split/seed lists, thresholds); resuming
with a different fingerprint is refused. Failed attempts are persisted with
their error type and counted in completion rates. Interrupted runs resume where
they stopped.

Summary (scripts/benchmark_summary.json/.md): median/IQR, cluster-bootstrap CI
over datasets, gate-pass rate, completion rate, duplicate sample checksums,
per-dataset KS medians and paired differences vs empirical_quantile.
"""
import argparse
import datetime
import fcntl
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import time
from math import comb
from pathlib import Path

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
DATASET_VERSION = 1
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


class IncompatibleResultsError(RuntimeError):
    """Raised when a results file was produced by a different experiment config."""


# ---------------------------------------------------------------- configuration
def _pkg_version(name):
    try:
        return importlib.metadata.version(name)
    except Exception:
        return None


def dependency_versions():
    return {
        "python": platform.python_version(),
        "numpy": _pkg_version("numpy"),
        "pandas": _pkg_version("pandas"),
        "scipy": _pkg_version("scipy"),
        "scikit-learn": _pkg_version("scikit-learn"),
        "ctgan": _pkg_version("ctgan"),
        "torch": _pkg_version("torch"),
        "sdv": _pkg_version("sdv"),
    }


DATA_MODEL = {
    "amount": "lognormal",
    "sigma_log": 0.9,
    "base_by_channel": {"web": 60.0, "app": 25.0, "pos": 400.0},
    "is_big_rule": "amount > BIG_THRESHOLD",
}


def experiment_config(split_seeds, seeds, epochs_override=None):
    configs = {k: dict(v) for k, v in CTGAN_CONFIGS.items()}
    if epochs_override is not None:
        for v in configs.values():
            v["epochs"] = int(epochs_override)
    return {
        "fingerprint_version": 2,
        "dataset_version": DATASET_VERSION,
        "design": ("3 independent 4000-row datasets (dataset seeds in split_seeds), each with one "
                   "stratified 80/20 split (random_state = dataset seed); shared across methods; "
                   "method seeds in seeds"),
        "fast_methods": list(FAST_METHODS),
        "n_rows": N,
        "p_chan": [float(x) for x in P_CHAN],
        "data_model": DATA_MODEL,
        "dependencies": dependency_versions(),
        "configs": configs,
        "split_seeds": list(split_seeds),
        "seeds": list(seeds),
        "ks_max": KS_MAX,
        "drift_max": DRIFT_MAX,
        "min_amount": MIN_AMOUNT,
        "big_threshold": BIG_THRESHOLD,
    }


def experiment_fingerprint(cfg):
    payload = json.dumps(cfg, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def ensure_results_file(path, cfg, fp):
    """Create or validate the results file under the same lock used by updates.

    Review 2027-01-01: initial creation outside the lock could overwrite runs
    recorded by a concurrent worker; a mismatching fingerprint now refuses to resume.
    """
    with open(path + ".lock", "a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                stored = data.get("experiment_fingerprint")
                if stored != fp:
                    raise IncompatibleResultsError(
                        f"results file {path} has experiment fingerprint {stored!r}, "
                        f"current run is {fp}. Use a new --out or delete the file; "
                        "refusing to mix incompatible results.")
                data.setdefault("failures", [])
                return data
            data = {
                "schema": "ctgan-vs-copula/benchmark_results/v1",
                "experiment_config": cfg,
                "experiment_fingerprint": fp,
                "thresholds": {"KS_MAX": KS_MAX, "DRIFT_MAX": DRIFT_MAX},
                "runs": [],
                "failures": [],
            }
            _write_atomic(path, data)
            return data
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def migrate_results_file(path):
    """Upgrade a results file from fingerprint v1 (pre-review-9) to the enriched v2.

    Metrics are untouched; the stored config gains fast_methods, dataset parameters
    and dependency versions. Refuses files whose stored fingerprint does not match
    their own config (tampered or foreign results).
    """
    with open(path + ".lock", "a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            cfg = data.get("experiment_config") or {}
            stored = data.get("experiment_fingerprint")
            if stored == experiment_fingerprint(cfg) and cfg.get("fingerprint_version") == 2:
                return data, False
            legacy_fp = hashlib.sha256(
                json.dumps(cfg, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
            if stored != legacy_fp:
                raise IncompatibleResultsError(
                    f"{path}: stored fingerprint does not match its stored config; cannot migrate")
            upgraded = dict(cfg)
            upgraded.setdefault("fingerprint_version", 2)
            upgraded.setdefault("fast_methods", list(FAST_METHODS))
            upgraded.setdefault("n_rows", N)
            upgraded.setdefault("p_chan", [float(x) for x in P_CHAN])
            upgraded.setdefault("data_model", DATA_MODEL)
            upgraded.setdefault("dependencies", dependency_versions())
            upgraded.setdefault("design", experiment_config(
                cfg.get("split_seeds", SPLIT_SEEDS), cfg.get("seeds", SEEDS))["design"])
            data["experiment_config"] = upgraded
            data["experiment_fingerprint"] = experiment_fingerprint(upgraded)
            data.setdefault("failures", [])
            # review 2027-01-01: keep provenance — dependencies were filled from the migration env
            data["migration"] = {
                "original_fingerprint": stored,
                "from_version": 1,
                "to_version": 2,
                "dependency_source": "migration_environment",
                "migrated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            _write_atomic(path, data)
            return data, True
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def classify_error(exc, stage, method=None):
    """Classify a benchmark failure: dependency / training / evaluation / serialization."""
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        return "dependency"
    if (method == "sdv_gaussian_copula" and isinstance(exc, RuntimeError)
            and "sdv" in str(exc).lower()):
        return "dependency"
    if stage == "evaluation":
        return "evaluation"
    if stage == "sample_serialization":
        return "serialization"
    return "training"


def record_failure(path, name, error, *, method=None, seed=None, config=None,
                   error_type="training", source="scripts/run_benchmark.py"):
    """Persist a failed attempt (locked, atomic), keyed by run name."""
    entry = {"name": name, "error_type": error_type, "error": str(error)[:500],
             "recorded_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if method:
        entry["method"] = method
    if config:
        entry.update(config)
    if seed is not None:
        entry["seed"] = seed
    entry["source"] = source
    with open(path + ".lock", "a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            failures = data.setdefault("failures", [])
            for i, old in enumerate(failures):
                if old.get("name") == name:
                    failures[i] = entry
                    break
            else:
                failures.append(entry)
            _write_atomic(path, data)
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


# --------------------------------------------------------------------------- data
def make_dataset(seed):
    rng = np.random.default_rng(seed)
    chan = rng.choice(["web", "app", "pos"], N, p=P_CHAN)
    base = np.where(chan == "pos", 400.0, np.where(chan == "app", 25.0, 60.0))
    amount = np.round(rng.lognormal(np.log(base), 0.9), 2)
    return pd.DataFrame({"amount": amount, "channel": chan,
                         "is_big": (amount > BIG_THRESHOLD).astype(int)})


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
    if len(syn) < n:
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
    """SDV GaussianCopulaSynthesizer with explicit model-level random state.

    SDV 2.2.1 samples with a hard-coded FIXED_RNG_SEED=73251 unless the model RNG
    is set (review 2027-01-01). np.random.seed() alone does NOT control it.
    """
    global _SDV_READY
    if _SDV_READY is None:
        try:
            from sdv.single_table import GaussianCopulaSynthesizer  # noqa: F401
            _SDV_READY = True
        except Exception as exc:
            print("WARNING: sdv unavailable:", exc, flush=True)
            _SDV_READY = False
    if not _SDV_READY:
        raise RuntimeError("sdv is not installed in this environment")

    from sdv.single_table import GaussianCopulaSynthesizer

    np.random.seed(seed)
    try:
        from sdv.metadata import Metadata
        metadata = Metadata.detect_from_dataframes({"transactions": train})
        model = GaussianCopulaSynthesizer(metadata)
        model.fit({"transactions": train})
        if hasattr(model, "_set_random_state"):  # override SDV's fixed 73251 sampling seed
            model._set_random_state(int(seed))
        out = model.sample(num_rows=n)
        return out["transactions"].reset_index(drop=True) if isinstance(out, dict) else out
    except ImportError:
        from sdv.metadata import SingleTableMetadata
        metadata = SingleTableMetadata()
        metadata.detect_from_dataframe(data=train)
        model = GaussianCopulaSynthesizer(metadata)
        model.fit(train)
        if hasattr(model, "_set_random_state"):
            model._set_random_state(int(seed))
        return model.sample(num_rows=n)


# -------------------------------------------------------------------- evaluation
def tv_distance(a, b):
    va, vb = pd.Series(a).value_counts(normalize=True), pd.Series(b).value_counts(normalize=True)
    idx = va.index.union(vb.index)
    return float(0.5 * (va.reindex(idx, fill_value=0) - vb.reindex(idx, fill_value=0)).abs().sum())


def canonical_ks(real, synth):
    """KS on the exact discrete grid for equal-sized samples (review 2027-01-01).

    For n == m the two-sample KS statistic takes values k/n; SciPy can return
    0.04999999999999999 for an exact 40/800 = 0.05, which flips the strict
    `KS < KS_MAX` gate. Normalise to the k/n grid before classification.
    """
    ks = float(ks_2samp(real, synth).statistic)
    n, m = len(real), len(synth)
    if n == m and n > 0:
        ks = round(ks * n) / n
    return ks


def evaluate(syn, test, train):
    raw_violations = violations(syn)["any_rule_violation"]  # before postprocessing
    syn = postprocess(syn)  # identical rules for every generator
    post_violations = violations(syn)["any_rule_violation"]
    ks = canonical_ks(test["amount"], syn["amount"])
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
        "rule_violations_raw": int(raw_violations),
        "rule_violations_post": int(post_violations),
    }


# ----------------------------------------------------------------------- summary
def med_iqr(values):
    values = np.asarray(values, dtype=float)
    return {"n": int(len(values)), "median": round(float(np.median(values)), 4),
            "q1": round(float(np.quantile(values, 0.25)), 4),
            "q3": round(float(np.quantile(values, 0.75)), 4)}


def cluster_bootstrap_ci(by_split, n_boot=2000, seed=7):
    """95% CI of the median by resampling datasets (clusters), not rows."""
    splits = sorted(by_split)
    if not splits:
        return None
    rng = np.random.default_rng(seed)
    stats = []
    for _ in range(n_boot):
        draw = rng.choice(splits, size=len(splits), replace=True)
        vals = np.concatenate([np.asarray(by_split[s], dtype=float) for s in draw])
        stats.append(float(np.median(vals)))
    return [round(float(np.quantile(stats, 0.025)), 4), round(float(np.quantile(stats, 0.975)), 4)]


def ci_note_for(n_datasets):
    """Dynamic explanation of the cluster-bootstrap limits for n datasets."""
    n = int(n_datasets)
    draws = n ** n if n > 0 else 0
    patterns = comb(2 * n - 1, n) if n >= 1 else 0
    return (f"Cluster bootstrap resamples the {n} dataset(s) only: {draws} ordered bootstrap "
            f"draws and {patterns} multiplicity pattern(s). These intervals are exploratory — "
            "do not claim statistical superiority from them; prefer adding independent datasets "
            "over adding method seeds.")


def _finite_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))


def validate_run_entry(r):
    """Return a list of missing/invalid publication fields for one successful run."""
    problems = []
    if not isinstance(r.get("sample_sha256"), str) or not r.get("sample_sha256"):
        problems.append("sample_sha256")
    for key in ("ks", "tv_chan", "exact_vs_train", "exact_vs_test"):
        if not _finite_number(r.get(key)):
            problems.append(key)
    dr = r.get("drift")
    if not isinstance(dr, dict):
        problems.append("drift")
    else:
        for c in CHANNELS:
            if not _finite_number(dr.get(c)):
                problems.append(f"drift.{c}")
    if not isinstance(r.get("gate_pass"), bool):
        problems.append("gate_pass")
    for key in ("rule_violations_raw", "rule_violations_post"):
        if key not in r or not isinstance(r.get(key), int) or isinstance(r.get(key), bool):
            problems.append(key)
    return problems


def summarize(results_path):
    with open(results_path, encoding="utf-8") as f:
        data = json.load(f)
    runs = data.get("runs", [])
    failures = data.get("failures", [])
    cfg = data.get("experiment_config") or {}
    planned_per_row = None
    if cfg.get("split_seeds") and cfg.get("seeds"):
        planned_per_row = len(cfg["split_seeds"]) * len(cfg["seeds"])

    def row_key(r):
        return r.get("config_name") or r.get("method", "?")

    # review 2027-01-01: a successful retry must not keep counting as an unresolved failure
    success_names = {r.get("name") for r in runs}
    failures_unresolved = [f for f in failures if f.get("name") not in success_names]
    failures_historical = [f for f in failures if f.get("name") in success_names]

    keys = []
    for r in runs:
        k = row_key(r)
        if k not in keys:
            keys.append(k)
    for f in failures:
        k = f.get("config_name") or f.get("method", "?")
        if k not in keys:
            keys.append(k)

    summary = {
        "n_runs": len(runs),
        "n_failures": len(failures),
        "n_failures_unresolved": len(failures_unresolved),
        "n_failures_historical": len(failures_historical),
        "experiment_fingerprint": data.get("experiment_fingerprint"),
        "design": cfg.get("design"),
        "thresholds": {"KS_MAX": KS_MAX, "DRIFT_MAX": DRIFT_MAX},
        "ci_note": ci_note_for(len(cfg.get("split_seeds") or SPLIT_SEEDS)),
        "rows": {},
        "duplicate_sample_checksums": [],
        "paired_differences": [],
        "paired_reference": None,
    }
    by_row = {}
    for k in keys:
        rs = [r for r in runs if row_key(r) == k]
        fs_unres = [f for f in failures_unresolved if (f.get("config_name") or f.get("method", "?")) == k]
        fs_hist = [f for f in failures_historical if (f.get("config_name") or f.get("method", "?")) == k]
        by_row[k] = rs
        splits_present = sorted({r["split_seed"] for r in rs})
        per_split = {}
        for s in splits_present:
            sub = [r["ks"] for r in rs if r.get("split_seed") == s]
            if sub:
                per_split[str(s)] = round(float(np.median(sub)), 4)
        ks_by_split = {s: [r["ks"] for r in rs if r.get("split_seed") == s] for s in splits_present}
        summary["rows"][k] = {
            "method": (rs[0].get("method") if rs else fs_unres[0].get("method") if fs_unres
                       else fs_hist[0].get("method") if fs_hist else None),
            "config": k,
            "planned": planned_per_row,
            "runs": len(rs),
            "failures": len(fs_unres),
            "failures_historical": len(fs_hist),
            "completion_rate": round(len(rs) / planned_per_row, 3) if planned_per_row else None,
            "ks": med_iqr([r["ks"] for r in rs]) if rs else None,
            "ks_ci95_cluster": cluster_bootstrap_ci(ks_by_split) if rs else None,
            "web_drift": med_iqr([r["drift"]["web"] for r in rs]) if rs else None,
            "max_abs_drift": med_iqr([max(abs(r["drift"][c]) for c in CHANNELS) for r in rs]) if rs else None,
            "gate_pass_rate": round(float(np.mean([r["gate_pass"] for r in rs])), 3) if rs else None,
            "raw_rule_violations": med_iqr([r.get("rule_violations_raw", 0) for r in rs]) if rs else None,
            "post_rule_violations": med_iqr([r.get("rule_violations_post", 0) for r in rs]) if rs else None,
            "exact_vs_train": med_iqr([r.get("exact_vs_train", 0.0) for r in rs]) if rs else None,
            "ks_median_by_split": per_split,
        }
        # duplicate sample checksums across seeds within the same dataset
        seen = {}
        for r in rs:
            sha = r.get("sample_sha256")
            if sha:
                seen.setdefault(r.get("split_seed"), {}).setdefault(sha, 0)
                seen[r.get("split_seed")][sha] += 1
        for s, m in seen.items():
            dups = [h for h, n in m.items() if n > 1]
            if dups:
                summary["duplicate_sample_checksums"].append(
                    {"row": k, "split_seed": s, "duplicate_samples": len(dups),
                     "seeds": len([r for r in rs if r.get("split_seed") == s])})

    # paired differences on identical (dataset, seed) cells, each row vs a reference
    present_rows = [k for k in keys if by_row[k]]
    reference = "empirical_quantile" if "empirical_quantile" in present_rows else (present_rows[0] if present_rows else None)
    summary["paired_reference"] = reference
    if reference:
        ref = {(r.get("split_seed"), r.get("seed")): r for r in by_row[reference]}
        for other in present_rows:
            if other == reference:
                continue
            oth = {(r.get("split_seed"), r.get("seed")): r for r in by_row[other]}
            cells = sorted(set(ref) & set(oth))
            if not cells:
                continue
            dks = {c[0]: [] for c in cells}
            dmax = {c[0]: [] for c in cells}
            for c in cells:
                dks[c[0]].append(oth[c]["ks"] - ref[c]["ks"])
                do = max(abs(oth[c]["drift"][ch]) for ch in CHANNELS)
                dr = max(abs(ref[c]["drift"][ch]) for ch in CHANNELS)
                dmax[c[0]].append(do - dr)
            all_dks = [v for vals in dks.values() for v in vals]
            all_dmax = [v for vals in dmax.values() for v in vals]
            summary["paired_differences"].append({
                "row": other, "reference": reference, "cells": len(cells),
                "median_ks_diff": round(float(np.median(all_dks)), 4),
                "ks_diff_ci95_cluster": cluster_bootstrap_ci(dks),
                "median_max_abs_drift_diff": round(float(np.median(all_dmax)), 4),
                "max_abs_drift_diff_ci95_cluster": cluster_bootstrap_ci(dmax),
            })

    # Expected cells come from the stored experiment configuration, NOT from whatever rows
    # happen to be present (review 2027-01-01: deriving expected from present rows made the
    # publication gate pass for an interrupted benchmark).
    expected_methods = list(cfg.get("fast_methods", [])) + list(cfg.get("configs", {}).keys())
    expected = {(m, s, sd)
                for m in expected_methods
                for s in (cfg.get("split_seeds") or [])
                for sd in (cfg.get("seeds") or [])}
    actual = {(row_key(r), r.get("split_seed"), r.get("seed")) for r in runs}
    missing = sorted(expected - actual)
    unexpected = sorted(actual - expected)
    invalid_runs = []
    gate_mismatches = []
    for r in runs:
        probs = validate_run_entry(r)
        if probs:
            invalid_runs.append({"name": r.get("name"), "problems": probs})
        if not probs:
            expected_gate = passes_gates(r["ks"], r["drift"])
            if bool(r["gate_pass"]) != bool(expected_gate):
                gate_mismatches.append({
                    "name": r.get("name"), "ks": r["ks"], "drift": r["drift"],
                    "recorded_gate_pass": r["gate_pass"], "expected_gate_pass": bool(expected_gate)})
    expected_paired = (len(cfg.get("seeds") or []) * len(cfg.get("split_seeds") or [])
                       if cfg.get("split_seeds") and cfg.get("seeds") else planned_per_row)
    summary["verification"] = {
        "expected_cells": len(expected),
        "cells_recorded": len(actual),
        "unique_cells": len(actual) == len(runs),
        "complete_cells": bool(expected) and actual == expected and len(runs) == len(expected),
        "missing_cells": [list(x) for x in missing],
        "unexpected_cells": [list(x) for x in unexpected],
        "invalid_runs": invalid_runs,
        "gate_mismatches": gate_mismatches,
        "planned_per_row": planned_per_row,
        "all_rows_complete": (all(v["runs"] == planned_per_row for v in summary["rows"].values())
                              if planned_per_row else None),
        "post_violations_total": int(sum(r.get("rule_violations_post", 0) for r in runs
                                       if isinstance(r.get("rule_violations_post"), int))),
        "raw_violation_runs": int(sum(1 for r in runs if r.get("rule_violations_raw", 0) > 0)),
        "unresolved_failures": len(failures_unresolved),
        "historical_failures": len(failures_historical),
        "duplicate_checksum_groups": len(summary["duplicate_sample_checksums"]),
        "paired_cells": {p["row"]: p["cells"] for p in summary["paired_differences"]},
        "paired_all_complete": (all(p["cells"] == expected_paired
                                    for p in summary["paired_differences"]) if expected_paired else None),
    }
    return summary


def publishable(summary):
    """Publication gate: complete configuration-derived cells, valid runs, no duplicates."""
    v = summary["verification"]
    completed = summary.get("completed_runs", len(summary.get("rows", {})))
    return bool(v["complete_cells"] and v["unique_cells"] and not v["invalid_runs"]
                and not v.get("gate_mismatches") and v["unresolved_failures"] == 0
                and v["duplicate_checksum_groups"] == 0
                and v["post_violations_total"] == 0 and v["paired_all_complete"]
                and v["cells_recorded"] == v["expected_cells"]
                and completed == v["expected_cells"])


def summary_md_path(sum_path):
    """Markdown path for a summary JSON path without clobbering non-.json names."""
    return str(Path(sum_path).with_suffix(".md"))


def summary_markdown(summary):
    lines = ["| method | runs/planned | KS median [Q1-Q3] | KS 95% CI (cluster) | web drift median | gate pass | raw viol. (median) | exact vs train |",
             "|---|---|---|---|---|---|---|---|"]
    for k, r in summary["rows"].items():
        if not r["runs"]:
            lines.append(f"| {k} | 0/{r['planned']} | - | - | - | - | - | - |")
            continue
        ks, wd, ex = r["ks"], r["web_drift"], r["exact_vs_train"]
        ci = r["ks_ci95_cluster"]
        lines.append(
            f"| {k} | {r['runs']}/{r['planned']} | {ks['median']:.4f} [{ks['q1']:.4f}-{ks['q3']:.4f}] | "
            f"[{ci[0]:.4f}-{ci[1]:.4f}] | {wd['median']:+.3f} | {r['gate_pass_rate']:.0%} | "
            f"{r['raw_rule_violations']['median']:.1f} | {ex['median']:.3f} |")
    if summary.get("ci_note"):
        lines.append("")
        lines.append("Note: " + summary["ci_note"])
    if summary["duplicate_sample_checksums"]:
        lines.append("")
        lines.append("WARNING: duplicate sample checksums across seeds: " +
                     json.dumps(summary["duplicate_sample_checksums"]))
    ref = summary.get("paired_reference") or "reference"
    lines.append("")
    lines.append(f"Paired differences (median over identical dataset x seed cells), vs {ref}:")
    lines.append("")
    lines.append("| row | cells | median KS diff | KS diff 95% CI | median abs-max-drift diff |")
    lines.append("|---|---|---|---|---|")
    for p in summary["paired_differences"]:
        ci = p["ks_diff_ci95_cluster"]
        ci_s = f"[{ci[0]:+.4f}-{ci[1]:+.4f}]" if ci else "-"
        lines.append(f"| {p['row']} | {p['cells']} | {p['median_ks_diff']:+.4f} | {ci_s} | "
                     f"{p['median_max_abs_drift_diff']:+.3f} |")
    v = summary.get("verification")
    if v:
        lines.append("")
        lines.append("Verification: " + json.dumps(v, sort_keys=True))
    return "\n".join(lines) + "\n"


# -------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true",
                    help="quick validation: 1 dataset, 1 seed, 2 CTGAN epochs, separate output files")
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

    cfg = experiment_config(split_seeds, seeds, epochs_override)
    fp = experiment_fingerprint(cfg)
    data = ensure_results_file(out, cfg, fp)  # creates under lock or refuses mismatching cache
    existing = {(r.get("config_name") or r.get("method"), r.get("split_seed"), r.get("seed"))
                for r in data["runs"]}
    n_failed_existing = len(data.get("failures", []))

    plan = []
    for split_seed in split_seeds:
        for method in FAST_METHODS:
            for seed in seeds:
                plan.append((split_seed, method, None, seed))
    for split_seed in split_seeds:
        for cfg_name, cfg_dict in cfg["configs"].items():
            for seed in seeds:
                plan.append((split_seed, "ctgan", (cfg_name, cfg_dict), seed))

    total = len(plan)
    print(f"benchmark plan: {total} runs, existing {len(existing)} ok, {n_failed_existing} failures, "
          f"fingerprint {fp[:12]}, out={out}", flush=True)
    for split_seed, method, cfg_pair, seed in plan:
        cfg_name, cfg_dict = (cfg_pair if cfg_pair else (None, None))
        key = (cfg_name or method, split_seed, seed)
        run_name = f"{cfg_name or method}|split{split_seed}|seed{seed}"
        if key in existing:
            continue
        train, test = split_dataset(split_seed)
        n = len(test)
        t0 = time.time()
        # generation, evaluation and sample serialization are all protected (review 2027-01-01):
        # a malformed sample must be recorded as a failed attempt, not kill the whole benchmark.
        stage = "generation"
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
                syn = ctgan_generate(train, n, seed, cfg_dict)
            stage = "evaluation"
            metrics = evaluate(syn, test, train)
            stage = "sample_serialization"
            sample_sha = frame_sha256(syn)
        except Exception as exc:  # persist every failure; never silently shrink a row
            error_type = classify_error(exc, stage, method)
            record_failure(out, run_name, f"{type(exc).__name__}: {exc}",
                           method=method, seed=seed,
                           config={"config_name": cfg_name or method, "split_seed": split_seed},
                           error_type=error_type)
            print(f"FAIL [{error_type}] {cfg_name or method} split={split_seed} seed={seed}: "
                  f"{type(exc).__name__}: {exc}", flush=True)
            continue
        duration = time.time() - t0
        # Persistence is intentionally outside the try: a storage failure must stop the run loudly.
        record_run(
            run_name, metrics, method=method, seed=seed,
            config={"config_name": cfg_name or method, "split_seed": split_seed,
                    "n_train": len(train), "n_test": len(test),
                    "duration_s": round(duration, 1)},
            sample_sha256=sample_sha,
            extra={"exact_vs_train": metrics["exact_vs_train"],
                   "exact_vs_test": metrics["exact_vs_test"],
                   "rule_violations_raw": metrics["rule_violations_raw"],
                   "rule_violations_post": metrics["rule_violations_post"]},
            source="scripts/run_benchmark.py", path=out,
        )
        existing.add(key)
        print(f"[{len(existing)}/{total}] {cfg_name or method} split={split_seed} seed={seed} "
              f"KS={metrics['ks']:.3f} gate={'PASS' if metrics['gate_pass'] else 'fail'} {duration:.1f}s",
              flush=True)

    summary = summarize(out)
    summary["completed_runs"] = len(existing)
    summary["planned_runs"] = total
    _write_atomic(sum_path, summary)
    md = summary_markdown(summary)
    md_path = summary_md_path(sum_path)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    print("\n" + md, flush=True)
    print("summary saved:", sum_path, md_path, flush=True)


if __name__ == "__main__":
    main()
