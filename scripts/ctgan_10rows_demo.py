#!/usr/bin/env python3
"""ctgan_10rows_demo.py — проверка претензии №1: тот самый сниппет на 10 строках.

Запуск: ~/opt/ctgan-venv/bin/python docs/examples/ctgan_10rows_demo.py

Что делает: 5 seed'ов, CTGAN(epochs=50) на таблице из поста (10 строк),
по 10 сэмплов; печатает отрицательные суммы, состав каналов и точные совпадения.
Результат в статье (v2):
  seed 1: negatives=2, mix pos 6 app 2 web 2, exact 0.00, min -22.32
  seed 2: negatives=7, mix web 7 pos 2 app 1, exact 0.00, min -73.55
  seed 3: negatives=0, mix app 5 pos 3 web 2, exact 0.00
  seed 4: negatives=0, mix pos 4 web 3 app 3, exact 0.00
  seed 5: negatives=1, mix pos 4 web 3 app 3, exact 0.00, min -43.45
"""
import numpy as np
import pandas as pd
import torch
from ctgan import CTGAN


def main():
    df = pd.DataFrame({
        "amount": [12.5, 45.0, 9.9, 120.0, 31.4, 88.0, 15.2, 64.5, 22.0, 95.3],
        "channel": ["web", "app", "web", "pos", "app", "web", "pos", "app", "web", "pos"],
    })
    print("real rows:", len(df), "| channel mix:",
          {k: int(v) for k, v in df["channel"].value_counts().items()})

    for seed in (1, 2, 3, 4, 5):
        np.random.seed(seed)
        torch.manual_seed(seed)
        model = CTGAN(epochs=50, enable_gpu=False, verbose=False)
        model.fit(df, ["channel"])
        synth = model.sample(10)
        negatives = int((synth["amount"] < 0).sum())
        mix = {k: int(v) for k, v in synth["channel"].value_counts().items()}
        exact = float(np.isin(synth["amount"].round(2), df["amount"]).mean())
        print(f"seed {seed}: negatives={negatives} mix={mix} exact_match={exact:.2f}")
        print(f"         min amount={synth['amount'].min():.2f}")


if __name__ == "__main__":
    main()
