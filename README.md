# CTGAN vs a copula baseline: quality gates for tabular synthetic data

What happens when you actually enforce pre-declared fidelity gates on a popular
"generate synthetic data in 5 minutes" recipe? This repo contains the code, data
and the write-up of the experiment.

**TL;DR.** On a 4,000-row, 3-column transactional table (web 55% / app 30% / pos 15%,
lognormal amounts with channel-dependent location), CTGAN 0.13.0 failed the
pre-declared gates in **9/9 runs** (best KS = 0.136 vs the KS < 0.05 gate; web-cheque
drift +62…+228%). An empirical-quantile copula for amount with a binned conditional for channel passed in 0.1 s (KS = 0.018); a textbook single-latent Gaussian copula passes KS (0.023) but fails the ±20% drift gate on web (+28%) — see "Naming correction" below.
Seed spread of CTGAN is as large as the spread across tuned configurations — so with
one run per config the tuning comparisons are noise. And the empirical-quantile
copula **copies values**: 42.5% of synthetic amounts exactly match a training value
(≈20.5% is the chance baseline from kopeck rounding).

## Contents

| Path | What it is |
|---|---|
| `article.md` | Write-up (Russian) — the Habr article: https://habr.com/ (link TBD) |
| `report.md` | Technical report: all runs, seeds, gates and numbers (rev. 10) |
| `synth_results.png`, `seed_vs_config.png`, `ecdf_ks.png`, `value_copy.png` | Figures for the article |
| `scripts/ctgan_synth_demo.py` | Ground-truth generator (seed 42) + baseline CTGAN sample |
| `scripts/ctgan_synth_tuned.py` | Tuning grid: log1p, batch 500→200, pac 10→5 |
| `scripts/ctgan_vs_copula.py` | CTGAN vs the empirical-quantile copula (binned conditional channel) under the gates |
| `scripts/copula_strict.py` | Textbook Gaussian copula baseline — passes KS but fails the drift gate |
| `scripts/ctgan_10rows_demo.py` | The original 10-row tutorial snippet, run as-is |
| `scripts/holdout_check.py` | 80/20 holdout + adversarial AUC check |
| `scripts/plot_synth_results.py`, `scripts/plot_habr_figs.py` | Figure generation |
| `scripts/synth_transactions.csv` | The saved 4,000-row CTGAN sample (baseline, 500 epochs) |
| `scripts/holdout_results.json` | Holdout results (regenerated rev. 6: consistent postprocessing, derived `is_big`) |
| `scripts/audit_synth_rules.py` | Business-rule audit of the saved synthetic sample: raw vs postprocessed |
| `scripts/gates.py` | Single source of truth for the acceptance gates and business rules |
| `scripts/experiment_runs.json` | Structured run metrics read by the plotting script |
| `scripts/runlog.py` | Persists each run's metrics, config, seed and sample checksum into `experiment_runs.json` |
| `tests/` | Unit tests for gates, rules, runlog, SDV seeding, benchmark verification and FSL-DM generation |
| `scripts/run_benchmark.py` | Robustness benchmark: 10 generator rows (4 CTGAN configs + 6 baselines) × 3 datasets × 5 seeds = 150 runs, fingerprint-guarded resume, failure log |
| `scripts/finalize_benchmark.py` | Migrates results fingerprint, recomputes summary, runs the publication verification gate |
| `scripts/benchmark_summary.md`, `scripts/benchmark_summary.json` | 150-run results: median/IQR, gate-pass rates, paired differences, verification block |
| `scripts/benchmark_results.json` | Per-run benchmark results (150 complete cells, identical cells across methods) |
| `fsldm/` | FSL-DM core data model implemented in PostgreSQL, run with Docker Compose; synthetic full-schema data generator in `fsldm/synthetic/` (`fsldm/README.md`) |

## Reproduce

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

# experiment commands first (they persist metrics into experiment_runs.json) ...
python scripts/ctgan_synth_demo.py      # ~5–10 min on CPU, writes synth_transactions.csv
python scripts/ctgan_synth_tuned.py
python scripts/ctgan_vs_copula.py
python scripts/ctgan_10rows_demo.py
python scripts/holdout_check.py
python scripts/copula_strict.py   # textbook Gaussian copula -> KS 0.023 but web drift +28% (fail)
python scripts/audit_synth_rules.py  # business-rule audit of synth_transactions.csv (raw vs postprocessed)
# ... then figures and checks, so plots reflect the latest measurements
python scripts/plot_synth_results.py
python scripts/plot_habr_figs.py
python -m unittest discover -s tests -v  # gates, business rules, runlog
```

The demo reports the CTGAN sample **before and after** the declared
postprocessing (amount clipped to >= 0.01, `is_big` re-derived as `amount > 200`):
the raw sample has 75 negative amounts and 666 rows with `is_big` inconsistent
with the amount (review 2027-01-01). The holdout harness applies the same
postprocessing to every generator, and the adversarial classifier derives
`is_big` from the amount for both sides.

## Robustness benchmark (150 runs)

`scripts/run_benchmark.py` runs 10 generator rows — the CTGAN grid (4 configs)
plus 6 baselines: empirical quantile, strict Gaussian copula, parametric
lognormal, SDV `GaussianCopulaSynthesizer` (2.2.1, model RNG set per seed — SDV
otherwise uses a fixed seed 73251), stratified bootstrap, independent true-law
samples — on 3 independent 4000-row datasets (seeds 42/43/44, one stratified
80/20 split each) × 5 seeds (7/13/21/42/99) = 150 runs. All runs share the same
train/test cells; each generator gets the same postprocessing; raw and
postprocessed rule violations are recorded separately. SDV runs are reproducible
per seed (checksums checked for duplicates).

Verification (finalizer exit 0): 150/150 complete cells, 0 unresolved failures,
0 duplicate sample checksums, 0 postprocessing violations, paired comparisons on
all 15 cells per row. Summary: `scripts/benchmark_summary.md`.

Headline results (median over 15 cells):

- **CTGAN grid**: 0% gate pass for all four configs; KS 0.150–0.204, web drift
  +45…+168%, raw rule violations 105–132 rows per sample before postprocessing.
- **Empirical quantile**: KS 0.0475, gate 40%, but 37.0% exact amount matches
  with train (value copying stays).
- **Parametric lognormal**: KS 0.0413, gate 40%, 16.9% exact matches — paired KS
  difference vs empirical quantile −0.0087 (exploratory cluster CI
  −0.0162…−0.0062), lower KS in 12/15 paired runs, lower max |drift| in 8/15,
  lower exact-match share in 15/15; close to the true-law baseline (16.3%). For
  this schema the fitted per-channel lognormal is the strongest practical
  candidate; the margin is modest and the CI is exploratory.
- **CTGAN tuning directionally helps**: `log+bs200+pac5` vs `log+bs200` — lower
  KS in 11/15 paired runs, lower max |drift| in 12/15, median paired KS
  improvement 0.0213, better median KS on all 3 datasets — but still 0% gate.
- **Strict Gaussian copula**: KS 0.0375 but web drift +32.5% → 0% gate; 38.4%
  exact matches. **SDV Gaussian copula**: KS 0.1338, 0% gate, median app drift
  +327.9% / pos −63.7%, 188 raw rule violations per sample.
  **Stratified bootstrap**: 33.3% gate (5/15) but 100% exact copies.
- **True-law samples**: 67% gate; in the 5 failures, 4 violate the POS drift
  threshold (only 2 violate KS) — channel-level mean noise, especially POS, is
  the main rejection source, not just the KS floor.
- **Boundary correction**: one bootstrap run with exact KS 0.05 (40/800) passed
  via SciPy floating point; gate normalised to the k/n grid and corrected to
  FAIL (pass rate 6/15 → 5/15). Gate classifications are re-checked by the
  validator (`gate_mismatches` must be empty).

Limitations: only 3 dataset clusters — the cluster-bootstrap CIs (27 ordered
draws / 10 multiplicity patterns) are exploratory; no statistical-superiority
claims. For a stronger design add independent datasets before adding seeds.

Every script seeds both NumPy and PyTorch before any CTGAN fit (CPU, `torch.manual_seed`), so runs are deterministic given the logged seeds; the report marks which numbers came from which run.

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

## Naming correction (after code review, 2027-01-01)

The baseline called "copula" in the article/report/figures is **not a full joint
Gaussian copula**: amount is an inverse-transform (empirical quantile) sampler and
channel comes from an empirical P(channel | amount-decile) pool; the MVN's two
indicator dimensions were sampled but unused (this was already noted in report
rev. 3, §3.2). Two things changed in the repo on 2027-01-01:

- `scripts/copula_strict.py` — a textbook Gaussian copula for the mixed pair
  (normal scores for amount + one probit latent for channel, ρ = 0.730 by MLE):
  KS 0.023 (pass), TV 0.007, drift app −15% / pos −16% / **web +28% → FAIL**.
- README, report §3.3 and the article addendum now say so explicitly.

So the headline "copula passes (KS 0.018)" holds only for the empirical-quantile
sampler with the binned channel conditional (which is tailored to this schema); a
strict Gaussian copula does not clear the drift gate on this data.

## License

(no license chosen yet)
