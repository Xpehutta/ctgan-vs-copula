#!/usr/bin/env python3
"""ctgan_synth_demo.py — честная демонстрация CTGAN на «банковском» датасете.

Отличие от поста @neuro_ready: нормальная выборка (4000 строк), реалистичная
структура (сумма лог-нормал, канал с дисбалансом, скрытая корреляция channel×amount),
и измерение качества, а не «head -n 3 и поверь на слово»:
  1. маргиналы: KS-статистика по amount, TV-расстояние по channel;
  2. корреляции: доля pos-транзакций и средний чек по каналам real vs synth;
  3. приватность-прокси: среднее расстояние до ближайшей реальной записи (NN-distance)
     и % синтетических строк, лежащих не дальше 5%-квантиля real→real;
  4. бизнес-правила (ревью 01.01.2027): отрицательные суммы, is_big != (amount > 200).

Ревью 01.01.2027: CTGAN сэмплирует is_big как отдельную категорию, поэтому до
постобработки он не согласован с amount; часть сумм отрицательна. Скрипт печатает
нарушения и метрики ДО и ПОСЛЕ объявленной постобработки (amount >= 0.01,
is_big := amount > 200) и сохраняет оба CSV.

Пороги берутся из gates.py (KS < 0.05, |drift| < 20% по каждому каналу).

Использование: PYTHONPATH=/home/openclaw/opt/ctgan-pkgs python3 scripts/ctgan_synth_demo.py
Результат: stdout-отчёт + scripts/synth_transactions.csv (raw)
           + scripts/synth_transactions_postprocessed.csv
"""
import os
import time

import numpy as np
import pandas as pd

from audit_synth_rules import postprocess, violations
from gates import BIG_THRESHOLD, DRIFT_MAX, KS_MAX, NN_QUANTILE, passes_gates
from runlog import record_run

np.random.seed(42)

# ---------- 1. «Реальные» транзакции (100% синтетический ground truth) ----------
N = 4000
p_chan = np.array([0.55, 0.30, 0.15])  # web / app / pos
channel = np.random.choice(["web", "app", "pos"], N, p=p_chan)
# скрытая структура: pos — крупные суммы, app — мелкие (это и должен выучить CTGAN)
base = np.where(channel == "pos", 400.0, np.where(channel == "app", 25.0, 60.0))
amount = np.round(np.random.lognormal(np.log(base), 0.9), 2)
df = pd.DataFrame({"amount": amount, "channel": channel})
df["is_big"] = (df["amount"] > BIG_THRESHOLD).astype(int)   # категориальный бинарник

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
from scipy.stats import ks_2samp

def tv_distance(a, b):
    """Total variation между двумя категориальными распределениями."""
    va, vb = pd.Series(a).value_counts(normalize=True), pd.Series(b).value_counts(normalize=True)
    idx = va.index.union(vb.index)
    return float(0.5 * (va.reindex(idx, fill_value=0) - vb.reindex(idx, fill_value=0)).abs().sum())


def gate_metrics(real, syn, tag):
    """KS по amount, TV по channel, дрейф среднего чека по каналам (порог из gates.py)."""
    ks = float(ks_2samp(real["amount"], syn["amount"]).statistic)
    tv_ch = tv_distance(real["channel"], syn["channel"])
    tv_big = tv_distance(real["is_big"], syn["is_big"])
    drifts = {}
    for c in ("web", "app", "pos"):
        mr = real.loc[real["channel"] == c, "amount"].mean()
        ms = syn.loc[syn["channel"] == c, "amount"].mean()
        drifts[c] = float(ms / mr - 1) if pd.notna(ms) else float("nan")
    ok = passes_gates(ks, drifts)
    print(f"[{tag}] KS={ks:.3f} (gate {KS_MAX}) TV_chan={tv_ch:.3f} TV_is_big={tv_big:.3f} | " +
          " ".join(f"{c} {d:+.1%}" for c, d in drifts.items()) +
          f" | drift gate ±{DRIFT_MAX:.0%} | {'PASS' if ok else 'fail'}")
    return {"ks": round(ks, 4), "tv_chan": round(tv_ch, 4), "tv_is_big": round(tv_big, 4),
            "drift": {k: round(v, 3) for k, v in drifts.items()}, "gate_pass": ok}


def corr_report(d, tag):
    g = d.groupby("channel")["amount"].agg(["mean", "count"])
    print(f"[{tag}] средний чек по каналам: " +
          ", ".join(f"{ch}: {r['mean']:.0f} (n={int(r['count'])})" for ch, r in g.iterrows()))

print("\n--- бизнес-правила (ревью 01.01.2027) ---")
print("[rules] raw CTGAN sample:", violations(synth))
synth_fixed = postprocess(synth)
print("[rules] after postprocess (amount >= 0.01, is_big := amount > 200):", violations(synth_fixed))

print("\n--- качество: raw vs postprocessed ---")
raw_metrics = gate_metrics(df, synth, "raw ")
fixed_metrics = gate_metrics(df, synth_fixed, "post")
corr_report(df, "real ")
corr_report(synth, "synth")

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
    # <= — иначе точные копии при нулевом квантиле (дубли сумм) не считались (ревью 01.01.2027)
    leak = float((nn <= np.quantile(nn_r, NN_QUANTILE)).mean())
    exact = float(np.isin(syn["amount"], real["amount"]).mean())
    print(f"[priv ] synth→real NN-dist: медиана {np.median(nn):.2f} (масштаб σ реальных); "
          f"real→real: {np.median(nn_r):.2f}; доля не дальше 5%-квантиля real→real: {leak:.1%}")
    print(f"[priv ] точные совпадения amount с реальными: {exact:.1%}")
    return {"nn_leak": leak, "exact_match": exact}


# независимая выборка из того же закона — база для доли точных совпадений
_rng = np.random.default_rng(123)
_ch_i = _rng.choice(["web", "app", "pos"], N, p=p_chan)
_base_i = np.where(_ch_i == "pos", 400.0, np.where(_ch_i == "app", 25.0, 60.0))
_amt_i = np.round(_rng.lognormal(np.log(_base_i), 0.9), 2)
print(f"[priv ] база: независимая выборка из того же закона совпадает с реальной по amount "
      f"в {np.isin(_amt_i, df['amount'].to_numpy()).mean():.1%} строк")

priv = nn_distance_report(df, synth, ("amount",))

print("\n=== ИТОГ ===")
print(f"raw:         KS={raw_metrics['ks']:.3f}  gate={'PASS' if raw_metrics['gate_pass'] else 'fail'}")
print(f"postprocess: KS={fixed_metrics['ks']:.3f}  gate={'PASS' if fixed_metrics['gate_pass'] else 'fail'}")
print(f"маргинал amount KS = {raw_metrics['ks']:.3f} (0 = идентично; <{KS_MAX} хорошо для N={N})")
print(f"маргинал channel TV = {raw_metrics['tv_chan']:.3f}, is_big TV = {raw_metrics['tv_is_big']:.3f}")
here = os.path.dirname(os.path.abspath(__file__))
out = os.path.join(here, "synth_transactions.csv")
synth.to_csv(out, index=False)
out_fixed = os.path.join(here, "synth_transactions_postprocessed.csv")
synth_fixed.to_csv(out_fixed, index=False)
print(f"synth saved: {out}")
print(f"postprocessed saved: {out_fixed}")

# persist metrics next to the sample (review 2027-01-01: plots read historical numbers)
record_run(
    "baseline-500ep", raw_metrics,
    method="ctgan", seed=42,
    config={"epochs": 500, "batch_size": 500, "generator_dim": "256x256",
            "discriminator_dim": "256x256", "discriminator_steps": 1},
    sample_path=out, source="scripts/ctgan_synth_demo.py",
)
print("recorded run: baseline-500ep -> scripts/experiment_runs.json")
