#!/usr/bin/env python3
"""ctgan_vs_copula.py — вторая итерация тюнинга, с честным дизайном эксперимента.

Урок grid-ранда (run 13:26): все 4 конфигурации CTGAN провалили KS<0.05, а разброс
между ними (+17%...+142% drift) подозрительно велик — значит GAN-шум на 4000×3
съедает эффект любых ручек. Эксперимент это проверяет:

  1. SEED REPLICATES: log+bs200 трижды с seed 7/13/21 — если разброс между сидами
     сопоставим с разбросом между конфигурациями, тюнинг бессмысленен при этом N.
  2. GAUSSIAN COPULA (реализация вручную через rdt — та же библиотека, что у CTGAN):
     маргиналы через empirical-transform, зависимость через копулу-корреляцию,
     сэмплирование MVN. Никакого GAN-тренинга, сходимость детерминирована.
     Это ответ на исходный вопрос поста: для маленьких таблиц — не CTGAN, а статистика.

Порог тот же: KS<0.05, |drift|<20% по каналам.

ПОПРАВКА (ревью 01.01.2027): этот baseline — НЕ совместная гауссова копула.
Сумма идёт через empirical quantile transform, канал — через эмпирический
P(channel | дециль z-суммы); два MVN-измерения (индикаторы web/app)
сэмплируются, но не используются. Строгая гауссова копула — scripts/copula_strict.py
(KS 0.023 проход, но дрейф web +28% → гейт ±20% не проходит).
"""
import time

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp, multivariate_normal

from gates import BIG_THRESHOLD, passes_gates
from runlog import frame_sha256, record_run

np.random.seed(42)
N = 4000
p_chan = np.array([0.55, 0.30, 0.15])
channel = np.random.choice(["web", "app", "pos"], N, p=p_chan)
base = np.where(channel == "pos", 400.0, np.where(channel == "app", 25.0, 60.0))
amount = np.round(np.random.lognormal(np.log(base), 0.9), 2)
df = pd.DataFrame({"amount": amount, "channel": channel})
df["is_big"] = (df["amount"] > BIG_THRESHOLD).astype(int)


def tv(a, b):
    va, vb = pd.Series(a).value_counts(normalize=True), pd.Series(b).value_counts(normalize=True)
    idx = va.index.union(vb.index)
    return float(0.5 * (va.reindex(idx, fill_value=0) - vb.reindex(idx, fill_value=0)).abs().sum())


def evaluate(syn, tag):
    ks = ks_2samp(df["amount"], syn["amount"]).statistic
    tv_c = tv(df["channel"], syn["channel"])
    mr = df.groupby("channel")["amount"].mean()
    ms = syn.groupby("channel")["amount"].mean()
    dr = {c: (ms.get(c, np.nan) - mr[c]) / mr[c] for c in mr.index}
    ok = passes_gates(ks, dr)
    print(f"[{tag:<20}] KS={ks:.3f} TV_chan={tv_c:.3f} | " +
          " ".join(f"{c} {d:+.0%}" for c, d in dr.items()) + f" | {'PASS' if ok else 'fail'}", flush=True)
    return {"ks": float(ks), "tv_chan": float(tv_c),
            "drift": {k: float(v) for k, v in dr.items()}, "gate_pass": ok}


# ---------- 1. CTGAN: три сида одной лучшей конфигурации ----------
# (пропускается env-флагом SKIP_CTGAN=1 — результаты уже сняты: KS 0.136–0.187,
#  web-drift между сидами +145%...+228% — разброс больше, чем эффект любых ручек)
if not __import__("os").environ.get("SKIP_CTGAN"):
    from ctgan import CTGAN

    train = df.copy()
    train["amount"] = np.log1p(train["amount"])
    for seed in (7, 13, 21):
        np.random.seed(seed)
        import torch
        torch.manual_seed(seed)
        t0 = time.time()
        m = CTGAN(epochs=300, batch_size=200, enable_gpu=False, verbose=False)
        m.fit(train, ["channel", "is_big"])
        syn = m.sample(N)
        syn["amount"] = np.expm1(syn["amount"]).clip(lower=0).round(2)
        print(f"  (ctgan seed={seed}: {time.time()-t0:.0f}s)", flush=True)
        metrics = evaluate(syn, f"ctgan s={seed} log+bs200")
        record_run(f"ctgan s={seed}", metrics, method="ctgan", seed=seed,
                   config={"epochs": 300, "batch_size": 200, "log_transform": True},
                   sample_sha256=frame_sha256(syn), source="scripts/ctgan_vs_copula.py")

# ---------- 2. Empirical-quantile copula (amount) + binned conditional channel ----------
t0 = time.time()
# категориальные — эмпирические распределения, числовые — empirical CDF → нормаль
from scipy.stats import norm

a = df["amount"].to_numpy()
# ranks → uniform → z (пропускаем ties простым jitter-рангом)
r = (pd.Series(a).rank(method="first").to_numpy() - 0.5) / len(a)
z_amt = norm.ppf(r)
ch = df["channel"].to_numpy()
big = df["is_big"].to_numpy()
# корреляция между z-amount и индикаторами каналов
X = np.column_stack([
    z_amt,
    (ch == "web").astype(float),
    (ch == "app").astype(float),
    # pos и is_big — линейно зависимые колонки не берём, копула на 3-мерной корр-матрице
])
corr = np.corrcoef(X.T)
mean0 = np.zeros(3)
zs = np.random.default_rng(5).multivariate_normal(mean0, corr, size=N)
# обратно к реальному масштабу — квантильная трансформация; каналы — из условного
# распределения P(channel | квантиль amount), 10 бинов по z
zb = np.digitize(z_amt, np.quantile(z_amt, np.linspace(0.1, 0.9, 9)))
syn_zb = np.digitize(zs[:, 0], np.quantile(z_amt, np.linspace(0.1, 0.9, 9)))
rng = np.random.default_rng(0)
ch_syn = np.empty(N, dtype=object)
for i in range(N):
    pool = ch[zb == syn_zb[i]]
    ch_syn[i] = rng.choice(pool)
syn_amt = np.quantile(a, np.clip(norm.cdf(zs[:, 0]), 0, 1))
synth_c = pd.DataFrame({"amount": np.round(syn_amt, 2), "channel": ch_syn})
synth_c["is_big"] = (synth_c["amount"] > BIG_THRESHOLD).astype(int)
print(f"  (emp-quantile copula + binned channel: {time.time()-t0:.1f}s, без обучения вообще)", flush=True)
metrics = evaluate(synth_c, "emp-quantile copula")
record_run("copula", metrics, method="empirical_quantile_binned",
           config={"rng_seed": 5, "n_bins": 10},
           sample_sha256=frame_sha256(synth_c), source="scripts/ctgan_vs_copula.py")
