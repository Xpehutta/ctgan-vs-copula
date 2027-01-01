#!/usr/bin/env python3
"""Strict (textbook) Gaussian copula baseline for amount + channel.

The paper's main "copula" baseline (ctgan_vs_copula.py, plot_habr_figs.py,
holdout_check.py) is an empirical-quantile copula for amount PLUS a binned
conditional sampler for channel (P(channel | amount z-bin) from the empirical
pool). That binned conditional is tuned to this schema — it is not a joint
Gaussian copula on (amount, channel).

This script is a genuine Gaussian copula on the mixed pair:
  - amount  -> normal scores z_amt = Phi^-1(rank/(n+1))
  - channel -> one latent normal Z_ch, ordered app < web < pos by mean amount,
               thresholds t1 = Phi^-1(p_app), t2 = Phi^-1(p_app + p_web)
  - correlation rho estimated by MLE over the observed categories
  - sample (z_amt, Z_ch) from bivariate normal; map back via empirical quantile
    and thresholds.

Result (seed 42, n=4000): KS 0.023 (passes <0.05), TV 0.007, but the drift gate
FAILS: app -15%, pos -16%, web +28% (limit +/-20%). So the claim "a Gaussian
copula passes" only holds for the binned-conditional variant, not for the
textbook copula.
"""
import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar
from scipy.stats import ks_2samp, norm

from gates import passes_gates
from runlog import frame_sha256, record_run

np.random.seed(42)
N = 4000
channel = np.random.choice(["web", "app", "pos"], N, p=[0.55, 0.30, 0.15])
base = np.where(channel == "pos", 400.0, np.where(channel == "app", 25.0, 60.0))
amount = np.round(np.random.lognormal(np.log(base), 0.9), 2)
df = pd.DataFrame({"amount": amount, "channel": channel})

a = df["amount"].to_numpy()
z = norm.ppf((pd.Series(a).rank(method="first").to_numpy() - 0.5) / len(a))
ch = df["channel"].to_numpy()
cats = ["app", "web", "pos"]                       # ordered by mean amount
p = np.array([(ch == c).mean() for c in cats])
t1, t2 = norm.ppf(p[0]), norm.ppf(p[0] + p[1])
codes = pd.Categorical(ch, categories=cats).codes


def nll(rho):
    m = rho * z
    s = np.sqrt(1 - rho ** 2)
    pc = np.column_stack([
        norm.cdf((t1 - m) / s),
        norm.cdf((t2 - m) / s) - norm.cdf((t1 - m) / s),
        1 - norm.cdf((t2 - m) / s),
    ])
    return -np.log(pc[np.arange(len(z)), codes]).sum()


rho = minimize_scalar(nll, bounds=(-0.99, 0.99), method="bounded").x
print(f"rho MLE = {rho:.3f}")

rng = np.random.default_rng(5)
zs = rng.multivariate_normal([0, 0], [[1, rho], [rho, 1]], size=N)
syn_amt = np.round(np.quantile(a, np.clip(norm.cdf(zs[:, 0]), 0, 1)), 2)
syn_ch = np.where(zs[:, 1] <= t1, "app", np.where(zs[:, 1] <= t2, "web", "pos"))
syn = pd.DataFrame({"amount": syn_amt, "channel": syn_ch})

ks = ks_2samp(df["amount"], syn["amount"]).statistic
mr = df.groupby("channel")["amount"].mean()
ms = syn.groupby("channel")["amount"].mean()
dr = {c: float(ms[c] / mr[c] - 1) for c in mr.index}
p = df["channel"].value_counts(normalize=True)
q = syn["channel"].value_counts(normalize=True)
idx = p.index.union(q.index)
tv = float(0.5 * (p.reindex(idx, fill_value=0) - q.reindex(idx, fill_value=0)).abs().sum())
print(f"KS = {ks:.3f}  TV = {tv:.3f}  drift = " +
      " ".join(f"{c} {d:+.0%}" for c, d in dr.items()))
ok = passes_gates(ks, dr)
print("gate:", "PASS" if ok else "FAIL")
record_run("gaussian copula (strict)",
           {"ks": float(ks), "tv_chan": float(tv), "drift": dr, "gate_pass": ok},
           method="gaussian_copula", config={"rho_mle": round(float(rho), 3), "rng_seed": 5},
           sample_sha256=frame_sha256(syn), source="scripts/copula_strict.py")
