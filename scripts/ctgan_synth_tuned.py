#!/usr/bin/env python3
"""ctgan_synth_tuned.py — тюнинг CTGAN против метрик из ctgan_synth_demo.py.

Гипотезы (поDiagnostic-результату baseline: KS amount = 0.21, web-чек 90→189):
  A. log-transform суммы перед подачей (CTGAN плохо ест тяжёлые хвосты; классика) + exp обратно;
  B. batch_size 500 → 200 (4000 строк = 20 батчей вместо 8, больше апдейтов критика на эпоху);
  C. pac 10 → 5 (мягче режим обучения GAN, меньше mode-collapse).

Метрики те же: KS (amount), TV (channel/is_big), drift pos/web/app чеков.
Порог приёмки: KS < 0.05 и |drift| < 20% по всем каналам.

Запуск: /home/openclaw/opt/ctgan-venv/bin/python docs/examples/ctgan_synth_tuned.py
"""
import time

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp

from gates import BIG_THRESHOLD, DRIFT_MAX, KS_MAX, passes_gates
from runlog import frame_sha256, record_run

# tag printed by this script -> name used in experiment_runs.json / plots
PLOT_NAMES = {"baseline-300": "base-300", "log-transform": "log"}

np.random.seed(42)

# ---------- данные те же, что в baseline-демо ----------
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


def evaluate(real, syn, tag):
    ks = ks_2samp(real["amount"], syn["amount"]).statistic
    tv_c = tv(real["channel"], syn["channel"])
    means_r = real.groupby("channel")["amount"].mean()
    means_s = syn.groupby("channel")["amount"].mean()
    drifts = {c: (means_s.get(c, np.nan) - means_r[c]) / means_r[c] for c in means_r.index}
    ok = passes_gates(ks, drifts)
    print(f"[{tag:<18}] KS={ks:.3f} TV_chan={tv_c:.3f} | " +
          " ".join(f"{c} {d:+.0%}" for c, d in drifts.items()) +
          f" | {'PASS' if ok else 'fail'}")
    return {"ks": float(ks), "tv_chan": float(tv_c),
            "drift": {k: float(v) for k, v in drifts.items()}, "gate_pass": ok}


def run(tag, seed=42, use_log=False, **kw):
    from ctgan import CTGAN
    import torch

    # seed BOTH generators for every configuration (review 2027-01-01: NumPy was
    # seeded once at import, so later runs depended on the order they were executed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    train = df.copy()
    if use_log:
        train["amount"] = np.log1p(train["amount"])
    t0 = time.time()
    epochs = kw.pop("epochs", 300)
    config = {"epochs": epochs, "log_transform": use_log, **kw}
    m = CTGAN(epochs=epochs, enable_gpu=False, verbose=False, **kw)
    m.fit(train, ["channel", "is_big"])
    syn = m.sample(N)
    if use_log:
        syn["amount"] = np.expm1(syn["amount"]).clip(lower=0).round(2)
    print(f"  ({tag}: {time.time()-t0:.0f}s)", flush=True)
    metrics = evaluate(df, syn, tag)
    record_run(PLOT_NAMES.get(tag, tag), metrics, method="ctgan", seed=seed,
               config=config, sample_sha256=frame_sha256(syn),
               source="scripts/ctgan_synth_tuned.py")
    return metrics


if __name__ == "__main__":
    print(f"порог приёмки: KS<{KS_MAX}, |drift|<{DRIFT_MAX:.0%} по каждому каналу; эпохи=300 (быстрее baseline 500)")
    run("baseline-300")                            # контроль: та же конфигурация, меньше эпох
    run("log-transform", use_log=True)             # гипотеза A
    run("log+bs200", use_log=True, batch_size=200) # A+B
    run("log+bs200+pac5", use_log=True, batch_size=200, pac=5)  # A+B+C
