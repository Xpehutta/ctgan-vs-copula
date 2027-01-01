#!/usr/bin/env python3
"""ctgan_synth_demo.py — честная демонстрация CTGAN на «банковском» датасете.

Отличие от поста @neuro_ready: нормальная выборка (4000 строк), реалистичная
структура (сумма лог-нормал, канал с дисбалансом, скрытая корреляция channel×amount),
и измерение качества, а не «head -n 3 и поверь на слово»:
  1. маргиналы: KS-статистика по amount, TV-расстояние по channel;
  2. корреляции: доля pos-транзакций и средний чек по каналам real vs synth;
  3. приватность-прокси: среднее расстояние до ближайшей реальной записи (NN-distance)
     и % синтетических строк, лежащих closer-to-реальной, чем к-соседняя реальная.

Использование: PYTHONPATH=/home/openclaw/opt/ctgan-pkgs python3 docs/examples/ctgan_synth_demo.py
Результат: stdout-отчёт + docs/examples/synth_transactions.csv
"""
import io
import os
import sys
import time

import numpy as np
import pandas as pd

np.random.seed(42)

# ---------- 1. «Реальные» транзакции (100% синтетический ground truth) ----------
N = 4000
p_chan = np.array([0.55, 0.30, 0.15])  # web / app / pos
channel = np.random.choice(["web", "app", "pos"], N, p=p_chan)
# скрытая структура: pos — крупные суммы, app — мелкие (это и должен выучить CTGAN)
base = np.where(channel == "pos", 400.0, np.where(channel == "app", 25.0, 60.0))
amount = np.round(np.random.lognormal(np.log(base), 0.9), 2)
df = pd.DataFrame({"amount": amount, "channel": channel})
df["is_big"] = (df["amount"] > 200).astype(int)   # категориальный бинарник

# ---------- 2. Обучение CTGAN ----------
from ctgan import CTGAN
import torch

torch.manual_seed(42)   # CTGAN trains on PyTorch RNG; seed it for reproducibility
t0 = time.time()
model = CTGAN(epochs=500, enable_gpu=False, generator_dim=(256, 256), discriminator_dim=(256, 256),
              discriminator_steps=1, verbose=False)
model.fit(df, discrete_columns=["channel", "is_big"])
synth = model.sample(N)
print(f"[train] CTGAN: {N} строк × эпох=500, {time.time()-t0:.0f}s (CPU)")

# ---------- 3. Метрики ----------
from scipy.stats import ks_2samp, gaussian_kde

def tv_distance(a, b):
    """Total variation между двумя категориальными распределениями."""
    va, vb = pd.Series(a).value_counts(normalize=True), pd.Series(b).value_counts(normalize=True)
    idx = va.index.union(vb.index)
    return float(0.5 * (va.reindex(idx, fill_value=0) - vb.reindex(idx, fill_value=0)).abs().sum())

ks = ks_2samp(df["amount"], synth["amount"]).statistic
tv = tv_distance(df["channel"], synth["channel"])
tv_big = tv_distance(df["is_big"], synth["is_big"])

def corr_report(d, tag):
    g = d.groupby("channel")["amount"].agg(["mean", "count"])
    print(f"[{tag}] средний чек по каналам: " +
          ", ".join(f"{ch}: {r['mean']:.0f} (n={int(r['count'])})" for ch, r in g.iterrows()))
corr_report(df, "real "); corr_report(synth, "synth")

# корреляция выжила? сравним pos-средний: real vs synth
pos_real = df[df.channel == "pos"]["amount"].mean()
pos_synth = synth[synth.channel == "pos"]["amount"].mean()
drift = abs(pos_synth - pos_real) / pos_real
print(f"[corr ] pos-чек drift: {drift:+.1%} ({'ХОРОШО' if drift < 0.25 else 'плохо'})")

# ---------- 4. Приватность: distance-to-closest-real ----------
def nn_distance_report(real, syn, cols=("amount",), scale=None):
    A = real[list(cols)].to_numpy(float)
    B = syn[list(cols)].to_numpy(float)
    scale = scale or A.std(0)
    A, B = A / scale, B / scale
    d = np.linalg.norm(B[:, None, :] - A[None, :, :], axis=2)   # 4000x4000 — терпимо
    nn = d.min(axis=1)
    # baseline: реальные записи к другим реальным
    dr = np.linalg.norm(A[:, None, :] - A[None, :, :], axis=2)
    np.fill_diagonal(dr, np.inf)
    nn_r = dr.min(axis=1)
    leak = float((nn < np.quantile(nn_r, 0.05)).mean())
    print(f"[priv ] synth→real NN-dist: медиана {np.median(nn):.2f} (масштаб σ реальных); "
          f"real→real: {np.median(nn_r):.2f}; доля подозрительно близких: {leak:.1%}")

nn_distance_report(df, synth, ("amount",))

print("\n=== ИТОГ ===")
print(f"маргинал amount KS = {ks:.3f} (0 = идентично; <0.05 хорошо для N={N})")
print(f"маргинал channel TV = {tv:.3f}, is_big TV = {tv_big:.3f}")
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "synth_transactions.csv")
synth.to_csv(out, index=False)
print(f"synth saved: {out}")
