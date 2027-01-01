#!/usr/bin/env python3
"""holdout_check.py — 80/20 holdout: copula, parametric-marginal baseline, CTGAN (3 seeds).

Note (review 2027-01-01): emp_quantile_sample() is an empirical-quantile transform for
amount + an empirical P(channel | amount-decile) pool for channel — not a joint
Gaussian copula (see scripts/copula_strict.py for a strict Gaussian copula).

Данные: 4000 синтетических транзакций (seed 42). Split train=3200 / test=800 (stratify=channel).
Все генераторы обучаются на train; fidelity (KS, TV, drift) меряется против test.
value-copy меряется против train (меморизация) и против test;
базовая линия — независимая выборка из истинного процесса, округлённая до копеек.
"""
import json
import os
import time

import numpy as np
import pandas as pd
import torch
from scipy.stats import ks_2samp, norm
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold, train_test_split

from audit_synth_rules import postprocess, violations
from gates import BIG_THRESHOLD, DRIFT_MAX, KS_MAX, passes_gates

HERE = os.path.dirname(os.path.abspath(__file__))

RNG = 42
N = 4000
P = np.array([0.55, 0.30, 0.15])


def make_data(seed=RNG):
    rng = np.random.default_rng(seed)
    chan = rng.choice(["web", "app", "pos"], N, p=P)
    base = np.where(chan == "pos", 400.0, np.where(chan == "app", 25.0, 60.0))
    amount = np.round(rng.lognormal(np.log(base), 0.9), 2)
    return pd.DataFrame({"amount": amount, "channel": chan, "is_big": (amount > BIG_THRESHOLD).astype(int)})


def sample_true(n, seed):
    rng = np.random.default_rng(seed)
    chan = rng.choice(["web", "app", "pos"], n, p=P)
    base = np.where(chan == "pos", 400.0, np.where(chan == "app", 25.0, 60.0))
    amount = np.round(rng.lognormal(np.log(base), 0.9), 2)
    return pd.DataFrame({"amount": amount, "channel": chan, "is_big": (amount > BIG_THRESHOLD).astype(int)})


def tv(a, b):
    va = pd.Series(a).value_counts(normalize=True)
    vb = pd.Series(b).value_counts(normalize=True)
    idx = va.index.union(vb.index)
    return float(0.5 * (va.reindex(idx, fill_value=0) - vb.reindex(idx, fill_value=0)).abs().sum())


def evaluate(syn, test, train, tag):
    ks = float(ks_2samp(test["amount"], syn["amount"]).statistic)
    tvc = tv(test["channel"], syn["channel"])
    drifts = {}
    for c in ("web", "app", "pos"):
        mr = test.loc[test["channel"] == c, "amount"].mean()
        sub = syn.loc[syn["channel"] == c, "amount"]
        drifts[c] = float(sub.mean() / mr - 1) if len(sub) else float("nan")
    out = dict(
        tag=tag,
        ks=round(ks, 4),
        tv=round(tvc, 4),
        drift={k: round(v, 3) for k, v in drifts.items()},
        gate_pass=passes_gates(ks, drifts),
        rule_violations=violations(syn),
        exact_vs_train=round(float(np.isin(syn["amount"].values, train["amount"].values).mean()), 4),
        exact_vs_test=round(float(np.isin(syn["amount"].values, test["amount"].values).mean()), 4),
    )
    print(json.dumps(out, ensure_ascii=False), flush=True)
    return out


def emp_quantile_sample(train, n, seed, parametric=False):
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
    if parametric:
        amts = np.empty(n)
        for c in ("web", "app", "pos"):
            x = train.loc[train["channel"] == c, "amount"]
            mu, sd = np.log(x).mean(), np.log(x).std(ddof=1)
            k = int((chs == c).sum())
            amts[chs == c] = np.round(pool_rng.lognormal(mu, sd, k), 2)
    else:
        amts = np.round(np.quantile(a, np.clip(norm.cdf(zs), 0, 1)), 2)
    syn = pd.DataFrame({"amount": amts, "channel": chs})
    syn["is_big"] = (syn["amount"] > BIG_THRESHOLD).astype(int)
    return syn


def ctgan_sample(train, n, seed):
    from ctgan import CTGAN
    np.random.seed(seed)
    torch.manual_seed(seed)
    tr = train.copy()
    tr["amount"] = np.log1p(tr["amount"])
    t0 = time.time()
    m = CTGAN(epochs=300, batch_size=200, enable_gpu=False, verbose=False)
    m.fit(tr, ["channel", "is_big"])
    s = m.sample(n)
    s["amount"] = np.expm1(s["amount"]).clip(lower=0).round(2)
    # identical postprocessing for every generator: derive is_big from amount
    # (review 2027-01-01: the adversarial classifier used CTGAN's sampled is_big
    # against a derived one, an asymmetry that could move the AUC)
    s = postprocess(s)
    print(f"  ctgan seed={seed}: {time.time()-t0:.0f}s", flush=True)
    return s


def adv_auc(real, synth, tag):
    def feat(df):
        X = pd.DataFrame({
            "log_amount": np.log1p(df["amount"].to_numpy()),
            # derived for both sides, never the generator's own flag
            "is_big": (df["amount"].to_numpy() > BIG_THRESHOLD).astype(float),
        })
        for c in ("web", "app", "pos"):
            X["ch_" + c] = (df["channel"].to_numpy() == c).astype(float)
        return X
    X = pd.concat([feat(real), feat(synth)], ignore_index=True)
    y = np.r_[np.zeros(len(real)), np.ones(len(synth))]
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=0)
    res = {}
    for name, clf in (("histgb", HistGradientBoostingClassifier(max_iter=120, random_state=0)),
                      ("logreg", LogisticRegression(max_iter=2000))):
        aucs = []
        for tr_i, te_i in skf.split(X, y):
            clf.fit(X.iloc[tr_i], y[tr_i])
            aucs.append(roc_auc_score(y[te_i], clf.predict_proba(X.iloc[te_i])[:, 1]))
        res[name] = round(float(np.mean(aucs)), 3)
    print(f"  adversarial AUC {tag}: {res}", flush=True)
    return res


def main():
    df = make_data()
    train, test = train_test_split(df, test_size=0.2, stratify=df["channel"], random_state=RNG)
    train = train.reset_index(drop=True); test = test.reset_index(drop=True)
    print("split:", len(train), len(test), test["channel"].value_counts(normalize=True).round(3).to_dict(), flush=True)

    results = {
        "split": {"n_train": len(train), "n_test": len(test)},
        "postprocessing": "amount clipped to >= 0.01 and is_big re-derived as amount > 200 for every generator",
        "gates": {"KS_MAX": KS_MAX, "DRIFT_MAX": DRIFT_MAX},
        "runs": [],
    }

    for seed in range(5):
        s = emp_quantile_sample(train, len(test), seed)
        r = evaluate(s, test, train, f"emp_quantile_binned_s{seed}")
        results["runs"].append(r)
    cp = emp_quantile_sample(train, len(test), 0, parametric=True)
    r = evaluate(cp, test, train, "emp_quantile_parametric")
    results["runs"].append(r)
    results["adv_auc"] = {"emp_quantile_parametric": adv_auc(test, cp, "emp_quantile_parametric")}

    s = emp_quantile_sample(train, len(test), 0)
    results["adv_auc"]["emp_quantile_binned"] = adv_auc(test, s, "emp_quantile_binned")

    # true-process samples as sampling-noise / baseline reference
    for seed in range(3):
        t = sample_true(len(test), 9000 + seed)
        results["runs"].append(evaluate(t, test, train, f"true_sample_s{seed}"))

    for seed in (7, 13, 21):
        s = ctgan_sample(train, len(test), seed)
        r = evaluate(s, test, train, f"ctgan_s{seed}")
        results["runs"].append(r)
        if seed == 7:
            results["adv_auc"]["ctgan_s7"] = adv_auc(test, s, "ctgan_s7")

    out_path = os.path.join(HERE, "holdout_results.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("saved", out_path, flush=True)


if __name__ == "__main__":
    main()
