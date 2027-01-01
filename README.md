# CTGAN vs Gaussian copula: quality gates for tabular synthetic data

What happens when you actually enforce pre-declared fidelity gates on a popular
"generate synthetic data in 5 minutes" recipe? This repo contains the code, data
and the write-up of the experiment.

**TL;DR.** On a 4,000-row, 3-column transactional table (web 55% / app 30% / pos 15%,
lognormal amounts with channel-dependent location), CTGAN 0.13.0 failed the
pre-declared gates in **9/9 runs** (best KS = 0.136 vs the KS < 0.05 gate; web-cheque
drift +62…+228%). A hand-rolled Gaussian copula passed in 0.1 s (KS = 0.018).
Seed spread of CTGAN is as large as the spread across tuned configurations — so with
one run per config the tuning comparisons are noise. And the empirical-quantile
copula **copies values**: 42.5% of synthetic amounts exactly match a training value
(≈20.5% is the chance baseline from kopeck rounding).

## Contents

| Path | What it is |
|---|---|
| `article.md` | Write-up (Russian) — the Habr article: https://habr.com/ (link TBD) |
| `report.md` | Technical report: all runs, seeds, gates and numbers (rev. 4) |
| `synth_results.png`, `seed_vs_config.png`, `ecdf_ks.png`, `value_copy.png` | Figures for the article |
| `scripts/ctgan_synth_demo.py` | Ground-truth generator (seed 42) + baseline CTGAN sample |
| `scripts/ctgan_synth_tuned.py` | Tuning grid: log1p, batch 500→200, pac 10→5 |
| `scripts/ctgan_vs_copula.py` | CTGAN vs Gaussian copula under the gates |
| `scripts/ctgan_10rows_demo.py` | The original 10-row tutorial snippet, run as-is |
| `scripts/holdout_check.py` | 80/20 holdout + adversarial AUC check |
| `scripts/plot_synth_results.py`, `scripts/plot_habr_figs.py` | Figure generation |
| `scripts/synth_transactions.csv` | The saved 4,000-row CTGAN sample (baseline, 500 epochs) |
| `scripts/holdout_results.json` | Holdout results |

## Reproduce

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

python scripts/ctgan_synth_demo.py      # ~5–10 min on CPU, writes synth_transactions.csv
python scripts/ctgan_synth_tuned.py
python scripts/ctgan_vs_copula.py
python scripts/ctgan_10rows_demo.py
python scripts/holdout_check.py
python scripts/plot_synth_results.py
python scripts/plot_habr_figs.py
```

Everything is deterministic given the logged seeds; the report marks which numbers
came from which run.

## Pre-declared gates (fixed before any run)

- KS(real, synth) < 0.05 (at 4000×4000 the KS noise floor is ≈0.030)
- mean cheque drift per channel |δ| < 20%
- value-copy share compared against the 20.5% kopeck-rounding baseline

## Caveats

Single schema, 3 features, synthetic ground truth, one developer; the comparison is
asymmetric (the copula's binned conditional is tailored to this schema; CTGAN got
tutorial-level effort); the holdout is only 800 rows. This is **not** a verdict on
GANs in general — at 50k+ rows with many columns and nonlinear dependencies the
picture is expected to differ.

## License

(no license chosen yet)
