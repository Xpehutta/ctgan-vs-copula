#!/usr/bin/env python3
"""plot_habr_figs.py — две доп. иллюстрации для статьи на Хабре.

  ecdf_ks.png     — ECDF реальных vs копула vs CTGAN, с аннотированным разрывом KS;
  value_copy.png  — гистограмма сумм: видно, что копула ставит значения ТОЧНО на
                    реальные (42.5% exact match), а гладкий генератор так не должен.
"""
import os
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy.stats import norm

HERE = os.path.dirname(os.path.abspath(__file__))
np.random.seed(42)
N = 4000
p = np.array([0.55, 0.30, 0.15])
ch = np.random.choice(["web", "app", "pos"], N, p=p)
base = np.where(ch == "pos", 400.0, np.where(ch == "app", 25.0, 60.0))
amt = np.round(np.random.lognormal(np.log(base), 0.9), 2)
real = np.sort(amt)

# --- copula sample (тот же код, что в ctgan_vs_copula.py, детерминированно) ---
r = (pd.Series(amt).rank(method="first").to_numpy() - 0.5) / N
z_amt = norm.ppf(r)
X = np.column_stack([z_amt, (ch == "web").astype(float), (ch == "app").astype(float)])
zs = np.random.default_rng(5).multivariate_normal(np.zeros(3), np.corrcoef(X.T), size=N)
cop_amt = np.round(np.quantile(amt, np.clip(norm.cdf(zs[:, 0]), 0, 1)), 2)

# --- CTGAN sample из сохранённого демо ---
ct_amt = pd.read_csv(os.path.join(HERE, "synth_transactions.csv"))["amount"].clip(upper=real.max() * 3)

# ============ fig 1: ECDF + KS gap ============
from scipy.stats import ks_2samp

ks_cop = ks_2samp(real, cop_amt).statistic
ks_ct = ks_2samp(real, ct_amt).statistic

fig, ax = plt.subplots(figsize=(8, 4.6))
for x, lab, c, ls in [(real, "real", "#111", "-"),
                      (np.sort(cop_amt), f"copula (KS={ks_cop:.3f})", "#1a7f37", "-"),
                      (np.sort(ct_amt), f"CTGAN 500ep (KS={ks_ct:.2f})", "#b3261e", "-")]:
    y = np.arange(1, len(x) + 1) / len(x)
    ax.plot(x, y, color=c, lw=1.8, ls=ls, label=lab)
# настоящий KS = максимум вертикального разрыва двух ECDF
grid = np.unique(np.concatenate([real, ct_amt]))
f_real = np.searchsorted(real, grid, side="right") / len(real)
f_ct = np.searchsorted(np.sort(ct_amt), grid, side="right") / len(ct_amt)
d = f_ct - f_real
iq = int(np.argmax(np.abs(d)))
xq = float(grid[iq]); gap = abs(float(d[iq]))
y_real = float(f_real[iq]); y_ct = float(f_ct[iq])
ax.plot([xq, xq], [y_real, y_ct], color="#b3261e", lw=2)
ax.annotate(f"KS-разрыв ≈ {gap:.2f} (максимум)", (xq, (y_real + y_ct) / 2),
            xytext=(xq * 1.15, 0.72), fontsize=10, color="#b3261e",
            arrowprops=dict(arrowstyle="->", color="#b3261e"))
ax.set_xscale("log"); ax.set_xlabel("сумма операции (log)")
ax.set_ylabel("ECDF: доля строк ≤ x"); ax.legend(loc="lower right")
ax.set_title("ECDF: чем дальше лесенки, тем хуже маргинал")
fig.tight_layout(); fig.savefig(os.path.join(HERE, "ecdf_ks.png"), dpi=130)

# ============ fig 2: value copy ============
exact_share = np.isin(cop_amt, real).mean()
fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
ax = axes[0]
bins = np.linspace(0, np.quantile(real, 0.98), 60)
ax.hist(real, bins=bins, alpha=.6, label="real", color="#111")
ax.hist(cop_amt, bins=bins, alpha=.55, label="copula", color="#1a7f37")
ax.set_yscale("log"); ax.set_title("Гистограмма: формы похожи…")
ax.legend()
ax = axes[1]
# крупный план: одна реальная «иголка» значения и копия копулы на том же месте
zoom_lo, zoom_hi = 17.5, 19.5
fine = np.linspace(zoom_lo, zoom_hi, 80)
ax.hist(real[(real > zoom_lo) & (real < zoom_hi)], bins=fine, alpha=.6, color="#111", label="real")
ax.hist(cop_amt[(cop_amt > zoom_lo) & (cop_amt < zoom_hi)], bins=fine, alpha=.6, color="#1a7f37", label="copula")
ax.set_title(f"Зум: копула ставит значения ЧИТО на реальные\n(exact match = {exact_share:.1%})")
ax.set_xlabel("сумма, ₽"); ax.legend()
fig.suptitle("Эмпирическая квантильная копула копирует значения", y=1.02)
fig.tight_layout(); fig.savefig(os.path.join(HERE, "value_copy.png"), dpi=130, bbox_inches="tight")
print(f"saved ecdf_ks.png, value_copy.png; exact_share={exact_share:.3f}")
