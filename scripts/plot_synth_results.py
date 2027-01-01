#!/usr/bin/env python3
"""plot_synth_results.py — итоговые графики эксперимента CTGAN vs copula.

Рисует 2 файла в docs/examples/:
  synth_results.png:
    A. Histogram+ECDF: real vs copula vs один CTGAN (лог-шкала суммы) — глазами видно хвост;
    B. Средний чек по каналам: real / copula / 3 сида CTGAN — столбики;
    C. Бар: KS по всем прогонам с порогом 0.05;
  seed_vs_config.png: разброс KS и web-drift между сидами vs между конфигурациями —
    «шум сида больше эффекта тюнинга» одной картинкой.

Числа прогонов читаются из scripts/experiment_runs.json (ревью 01.01.2027:
раньше они были захардкожены в этом файле и расходились с отчётом — app-drift
baseline-500ep был −2.7% здесь, −8% в отчёте и −6.1% по фактическому CSV).
Пороги линий — из gates.py.
"""
import json
import os

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from gates import DRIFT_MAX, KS_MAX
from runlog import check_sample

HERE = os.path.dirname(os.path.abspath(__file__))
np.random.seed(42)

# --- ground truth (та же генерация, что в демо) ---
N = 4000
p_chan = np.array([0.55, 0.30, 0.15])
channel = np.random.choice(["web", "app", "pos"], N, p=p_chan)
base = np.where(channel == "pos", 400.0, np.where(channel == "app", 25.0, 60.0))
amount = np.round(np.random.lognormal(np.log(base), 0.9), 2)
real = pd.DataFrame({"amount": amount, "channel": channel})

# --- copula (детерминированная, переигрывается за 0.1с) ---
from scipy.stats import norm
a = real["amount"].to_numpy()
r = (pd.Series(a).rank(method="first").to_numpy() - 0.5) / len(a)
z_amt = norm.ppf(r)
ch = real["channel"].to_numpy()
X = np.column_stack([z_amt, (ch == "web").astype(float), (ch == "app").astype(float)])
corr = np.corrcoef(X.T)
zs = np.random.default_rng(5).multivariate_normal(np.zeros(3), corr, size=N)
zb = np.digitize(z_amt, np.quantile(z_amt, np.linspace(.1, .9, 9)))
syn_zb = np.digitize(zs[:, 0], np.quantile(z_amt, np.linspace(.1, .9, 9)))
rng = np.random.default_rng(0)
ch_syn = np.array([rng.choice(ch[zb == b]) for b in syn_zb], dtype=object)
syn_amt = np.quantile(a, np.clip(norm.cdf(zs[:, 0]), 0, 1))
cop = pd.DataFrame({"amount": np.round(syn_amt, 2), "channel": ch_syn})

# --- CTGAN baseline из сохранённого synth.csv (500 эпох, seed 42) ---
ctgan_base = pd.read_csv(os.path.join(HERE, "synth_transactions.csv"))

# --- метрики прогонов: единый структурированный файл, не константы в коде ---
with open(os.path.join(HERE, "experiment_runs.json"), encoding="utf-8") as f:
    RUNS = json.load(f)
for _run in RUNS["runs"]:
    _warning = check_sample(_run)
    if _warning:
        print("WARNING:", _warning)
runs = {   # name: (KS, web drift, pos drift, app drift)
    r["name"]: (r["ks"], r["drift"]["web"], r["drift"]["pos"], r["drift"]["app"])
    for r in RUNS["runs"]
}

fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))
ax = axes[0]
bins = np.linspace(0, np.quantile(a, 0.98), 50)
ax.hist(a, bins=bins, alpha=0.55, label="real", color="#333")
ax.hist(cop["amount"], bins=bins, alpha=0.55,
        label=f"copula (KS {runs['copula'][0]:.3f})", color="#1a7f37")
ax.hist(ctgan_base["amount"].clip(upper=a.max()), bins=bins, alpha=0.55,
        label=f"CTGAN 500ep (KS {runs['baseline-500ep'][0]:.3f})", color="#b3261e")
ax.set_yscale("log"); ax.set_title("A. amount distribution (log counts)")
ax.legend(fontsize=8); ax.set_xlabel("amount")

ax = axes[1]
order = ["app", "web", "pos"]
means = {
    "real": real.groupby("channel")["amount"].mean(),
    "copula": cop.groupby("channel")["amount"].mean(),
    "CTGAN base": ctgan_base.groupby("channel")["amount"].mean(),
}
x = np.arange(len(order)); w = 0.25
colors = ["#333", "#1a7f37", "#b3261e"]
for i, (k, m) in enumerate(means.items()):
    ax.bar(x + (i - 1) * w, [m.get(c, 0) for c in order], w, label=k, color=colors[i], alpha=.85)
ax.set_yscale("log"); ax.set_xticks(x, order); ax.set_title("B. mean cheque per channel")
ax.legend(fontsize=8)

ax = axes[2]
names = list(runs); ks_vals = [v[0] for v in runs.values()]
cl = ["#1a7f37" if "copula" in k else "#b3261e" for k in names]
ax.barh(names[::-1], ks_vals[::-1], color=cl[::-1], alpha=.8)
ax.axvline(KS_MAX, color="k", ls="--", lw=1)
ax.text(KS_MAX + 0.005, 0.2, f"gate {KS_MAX:g}", fontsize=8)
ax.set_title("C. KS statistic by run"); ax.set_xlabel("KS(real, synth)")

fig.tight_layout(); fig.savefig(os.path.join(HERE, "synth_results.png"), dpi=130)

# --- second figure: seed noise vs config effect ---
cfg_names = ["base-300", "log", "log+bs200", "log+bs200+pac5"]
cfg_ks = [runs[c][0] for c in cfg_names]; cfg_web = [runs[c][1] for c in cfg_names]
seed_ks = [runs[f"ctgan s={s}"][0] for s in (7, 13, 21)]
seed_web = [runs[f"ctgan s={s}"][1] for s in (7, 13, 21)]
fig, axes = plt.subplots(1, 2, figsize=(10, 4))
ax = axes[0]
ax.boxplot([cfg_ks, seed_ks], tick_labels=["configurations\n(1 seed each)", "seeds\n(same config)"])
ax.axhline(KS_MAX, ls="--", c="k", lw=1); ax.set_ylabel("KS")
ax.set_title("KS spread: config vs seed")
ax = axes[1]
ax.boxplot([cfg_web, seed_web], tick_labels=["configurations", "seeds"])
ax.axhline(DRIFT_MAX, ls="--", c="k", lw=1); ax.axhline(-DRIFT_MAX, ls="--", c="k", lw=1)
ax.set_ylabel("web cheque drift")
ax.set_title(f"web drift: config vs seed (gate ±{DRIFT_MAX:.0%})")
fig.tight_layout(); fig.savefig(os.path.join(HERE, "seed_vs_config.png"), dpi=130)
print("saved:", "synth_results.png", "seed_vs_config.png")
