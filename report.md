# Synthetic Tabular Data: CTGAN vs Gaussian Copula — Experiment Report

_Date: 2026-12-19 · **rev. 10** — review 12 corrections (2027-01-01): KS boundary normalisation (bootstrap gate 5/15), true-law failure decomposition, per-channel lognormal recommendation, CTGAN paired tuning results (change log §8) · Workspace: ml-production-learning · Author: ML-Mentor (with requests from Nikolay)_
_Artifacts: `docs/examples/ctgan_synth_demo.py`, `ctgan_synth_tuned.py`, `ctgan_vs_copula.py`, `plot_synth_results.py`, `synth_transactions.csv`, `synth_results.png`, `seed_vs_config.png` · Commits: 436cc0d, ce3bcd9, 4280fef_

## 1. Context and question

A forwarded tutorial post (Telegram channel @neuro_ready, 2026-12-19) presented CTGAN synthetic-data generation as a ready-to-use recipe: train `CTGAN` on a **10-row** toy table, sample 10 rows, done. My review of the post claimed:

1. The API code is correct but the demo size is pedagogically dishonest — CTGAN is a GAN and cannot learn a distribution from 10 rows;
2. Quality must be **measured**, not assumed;
3. For small tables, a statistical synthesizer (Gaussian copula) likely dominates a GAN.

This report tests all three claims empirically. The practical motivation: generating ПДн-free test fixtures for the bank DWH (152-ФЗ constraint), where "plausible-looking data" is a safety-critical claim, not a demo.

## 2. Experimental design

### 2.1 Data

A synthetic "ground truth" mimicking payment transactions, N = 4000 (generated with fixed seed; 100% synthetic, no real data involved):

- `channel` — categorical, imbalanced: web 55%, app 30%, pos 15%
- `amount` — log-normal with **channel-dependent location** (the hidden correlation CTGAN must learn): pos ≈ ₽400 base, web ≈ ₽60, app ≈ ₽25, σ_log = 0.9
- `is_big` — derived binary (amount > 200)

### 2.2 Acceptance gate (declared before the runs)

| Metric | Threshold | Meaning |
|---|---|---|
| KS distance (amount, real vs synth) | **< 0.05** | marginal distribution match |
| mean-cheque drift per channel | **\|·\| < 20%** | cross-column correlation preserved |
| TV distance (channel, is_big) | reported, no gate | category mix |
| NN-distance privacy proxy | reported with caveat | 1-D distance is degenerate; see §5.4 |

Thresholds are defined once in `scripts/gates.py` (`KS_MAX = 0.05`, `DRIFT_MAX = 0.20`) and imported by every script; the demo used to check POS drift against 25% while this table declares 20%.

### 2.3 Methods compared

**CTGAN** (ctgan 0.13.0, CPU torch 2.16): grid of 4 configurations (log-transform of amount, batch_size 500→200, pac 10→5) + **seed-replicate experiment**: best config × 3 seeds {7, 13, 21}, 300 epochs each, ~65 s/run.

**Copula-grade baseline** (hand-rolled, ~0.1 s, no training): rank → normal scores → draw normal scores → quantile-transform back; channel sampled from the empirical P(channel | decile of amount-z) (10 bins). Rev. 3: the script also built a 3-dim correlation matrix with web/app indicators and passed it to the multivariate normal, but the channel ended up coming from the bins, so those two MVN dimensions were unused; the final generator is an inverse-transform sampler with an empirical marginal and a binned conditional, not a full Gaussian copula. Same outputs, same numbers.

### 2.4 Execution environment

Host friendbox, Python 3.12 venv (`~/opt/ctgan-venv`) built with `uv` (system pip on py3.14 timed out 3× — see lessons §6.5). Everything deterministic given logged seeds.

## 3. Results

### 3.1 Round 1 — hyperparameter tuning, 1 seed each (all fail)

| Config | KS | TV(chan) | app drift | pos drift | web drift | Gate |
|---|---|---|---|---|---|---|
| baseline-demo 150ep | 0.207 | 0.155 | −3% | +25% | +91% | fail |
| baseline-demo 500ep | 0.210 | 0.149 | −6.1% | +16% | +110% | fail |
| base-300 | 0.206 | 0.206 | +31% | +31% | +62% | fail |
| log-transform | 0.198 | 0.210 | −14% | +112% | +112% | fail |
| log + bs200 | 0.180 | 0.173 | +5% | +17% | +76% | fail |
| log + bs200 + pac5 | 0.199 | 0.150 | +11% | +82% | +142% | fail |

Rev. 6: the app drift of the 500-epoch baseline was re-measured from the committed CSV (app −6.1%, pos +16.2%, web +110.3%, KS 0.2095); rev. 5 printed −8% and the plotting script hard-coded −2.7%.

### 3.2 Round 2 — same best config (log+bs200), three seeds

| Seed | KS | app drift | pos drift | web drift | Gate |
|---|---|---|---|---|---|
| 7 | 0.136 | +14% | −22% | +145% | fail |
| 13 | 0.184 | +48% | +9% | +222% | fail |
| 21 | 0.187 | −1% | +39% | +228% | fail |

### 3.3 Copula baseline

| Method | Time | KS | TV(chan) | app | pos | web | Gate |
|---|---|---|---|---|---|---|---|
| Empirical-quantile copula (amount) + binned channel conditional | **0.1 s** | **0.018** | 0.007 | +1% | −11% | +11% | **PASS** |
| Textbook Gaussian copula (probit latent, ρ=0.730 by MLE) | — | 0.023 | 0.007 | −15% | −16% | +28% | **fail** (web drift) |

The first row is the baseline the article calls "copula": empirical quantile
transform for amount and an empirical P(channel | amount-decile) pool for channel.
It is an inverse-transform sampler with a binned conditional, not a joint Gaussian
copula (the 3-dim MVN's web/app dimensions were sampled but never used — noted in
§3.2, rev. 3). The second row is a genuine Gaussian copula on the mixed pair
(`scripts/copula_strict.py`, added 2027-01-01): normal scores for amount, one
probit latent for channel ordered app < web < pos, correlation by MLE. It passes
KS and TV but **fails the ±20% drift gate on web (+28%)** — so the "copula passes"
claim is true only for the binned-conditional variant.

### 3.4 Figures

`synth_results.png` — (A) amount distributions log-count: CTGAN density visibly inflated in the low-value region and thin in the tail; (B) mean cheque per channel, log scale: copula bars track real, CTGAN overshoots web; (C) KS bar chart, 9 red CTGAN runs clustered 0.136–0.210, copula alone below the 0.05 gate line.

`seed_vs_config.png` — boxplots of KS and web-drift: **spread across seeds of one config ≥ spread across four different configs.** The tuning ranking from round 1 was largely noise.

### 3.5 Holdout 80/20 and adversarial AUC (rev. 4)

Split 3200 train / 800 test (stratify=channel, random_state=42). Generators are built on train; fidelity is measured against test; exact-match is measured against train (memorization) and test; reference = independent true-law samples (3 seeds).

| Generator | KS vs test | TV | web | app | pos | exact vs train | exact vs test | Passes gates |
|---|---|---|---|---|---|---|---|---|
| true-law sample (3 seeds) | 0.025–0.051 | 0.011–0.040 | −11…−2% | −19…−9% | +1…+30% | 15–18% | 3.6–5.4% | 1/3 |
| empirical copula (5 seeds) | 0.028–0.071 | 0.011–0.025 | −9…+3% | −22…−7% | −1…+17% | 35–43% | 3.8–5.9% | 2/5 |
| parametric marginals (own per-channel lognormal; 1 seed; SDV not run) | 0.063 | 0.011 | −14.6% | −20.9% | +44.0% | 17.9% | 4.5% | 0/1 |
| CTGAN log+bs200, seeds 7/13/21 | 0.106–0.243 | 0.144–0.194 | +45…+225% | −14…+62% | −4…+161% | 11–15% | 3.1–5.5% | 0/3 |

Gates applied to these holdout runs: empirical copula 2/5, parametric 0/1, CTGAN 0/3, **independent true-law sample 1/3** — at n=800 the declared KS gate is stricter than the sampling noise itself, so acceptance has to be read against that baseline (rev. 6).

- **KS gate 0.05 is below the 5% critical value for 800×800 (~0.068).** Even true-law samples sometimes exceed it; holdout gates need a larger test set or an n-adjusted threshold.
- **Value-copy is memorization of train rows:** 35–43% vs 15–18% for an independent sample; against test rows all generators sit at 3–6% (cent-grid density). Parametric marginals bring exact-vs-train to 17.9%, i.e. to the baseline.
- **CTGAN fails on holdout for every seed** (KS 0.106–0.243); its excess is distributional, not memorization.
- **Adversarial AUC** (5-fold; features log-amount, is_big derived from amount on both sides, channel one-hot; HistGB/logreg): empirical copula 0.51/0.52, parametric 0.53/0.50, CTGAN seed 7 0.63/0.65. Independent confirmation: copula is indistinguishable on these features, CTGAN is not. (Rev. 6, regenerated: previously 0.68/0.64 for CTGAN — that run fed the classifier CTGAN's sampled is_big against the baseline's derived flag.)
- Parametric marginals did not improve fidelity on holdout (KS 0.063; pos drift +44%, but test pos n=122 and true-sample drift reaches +30%): need ≥5 seeds; SDV `GaussianCopulaSynthesizer` still not run.
- Artifacts: `scripts/holdout_check.py`, `scripts/holdout_results.json` (saved next to the script, rev. 6).

### 3.6 Business-rule audit (rev. 6)

The gate in §2.2 checks marginals and channel means only. It does not check that the
synthetic rows obey the schema's own rules (`is_big = amount > 200`, positive amount).
Direct audit of the committed 4,000-row sample (`scripts/audit_synth_rules.py`):

| Check | Raw CTGAN sample | After postprocessing |
|---|---|---|
| Invalid amount (non-finite, < ₽0.01; all 75 are negative) | 75 rows (1.88%) | 0 |
| `is_big` inconsistent with `amount > 200` | 666 rows (16.65%) | 0 |
| — amount ≤ 200 flagged big | 374 | 0 |
| — amount > 200 flagged small | 292 | 0 |
| Rows with any rule violation | 736 (18.4%) | 0 |
| KS(amount) | 0.2095 | 0.2095 |
| Mean-cheque drift web / app / pos | +110.3% / −6.1% / +16.2% | +110.4% / −5.3% / +16.2% |
| Gate (KS < 0.05, \|drift\| < 20%) | fail | fail |
| Exact amount matches vs real | 0.0% (0 rows, float precision) | 14.825% (593 rows, rounded to kopecks) |

Postprocessing = clip amount to ≥ ₽0.01 and re-derive `is_big`; it removes the rule
violations but does not rescue fidelity (CTGAN still fails both gates). The violations
follow from construction: `is_big` was passed to CTGAN as a free discrete column
instead of being derived from the generated amount. For privacy, the exact-match
share depends on monetary precision: the raw CTGAN sample is continuous (0 exact
matches at float precision), but after postprocessing rounds it to kopecks, 593
rows (14.825%) equal a real amount. At the same precision an independent log-normal
draw matches 21.0% (19.3–21.9%), so CTGAN is below the independent-draw baseline;
the metric alone does not establish privacy (see the holdout value-copy numbers).

The demo now reports raw and postprocessed metrics separately and saves both CSVs
(`synth_transactions.csv`, `synth_transactions_postprocessed.csv`). The holdout
harness applies the same postprocessing to every generator and the adversarial
classifier derives `is_big` from the amount on both sides (previously CTGAN's
sampled flag was compared against the baseline's derived flag).

### 3.7 Robustness benchmark: 3 datasets × 5 seeds × 10 generator rows (rev. 10)

Design: 3 independent 4000-row datasets (seeds 42/43/44), one stratified 80/20 split each
(train 3200 / test 800), 5 method seeds (7/13/21/42/99), 10 generator rows (4 CTGAN
configurations + 6 baselines) = 150 runs. All methods share the same dataset × split cells
and identical postprocessing; raw and postprocessed business-rule violations are recorded
separately. SDV 2.2.1 samples with a model-level RNG seeded per run (its default is a fixed
seed 73251); sample checksums show 5/5 unique samples per dataset. Publication verification:
150/150 expected cells, 0 unresolved failures, 0 duplicate checksums, 0 postprocessing
violations, 0 gate-classification mismatches, paired comparisons on all 15 cells; results in
`scripts/benchmark_results.json`, summary `scripts/benchmark_summary.md`.

Rev. 10 correction: the two-sample KS statistic for equal n lies on the discrete k/n grid;
SciPy returned 0.04999999999999999 for an exact 40/800 = 0.05 and one bootstrap run
(`stratified_bootstrap|split44|seed7`) was classified PASS. Evaluation now normalises KS to
	extit{k/n} before the strict `KS < 0.05` gate; that run is FAIL and bootstrap gate pass is
5/15 (33.3%), not 6/15. The validator re-checks every stored gate classification.

| Method | Runs | KS median [Q1–Q3] | Gate pass | Web drift median | Exact vs train | Raw violations (median) |
|---|---|---|---|---|---|---|
| empirical_quantile | 15 | 0.0475 [0.0400–0.0644] | 40% | +11.7% | 37.0% | 0 |
| strict_gaussian_copula | 15 | 0.0375 [0.0300–0.0444] | 0% | +32.5% | 38.4% | 0 |
| parametric_lognormal | 15 | 0.0413 [0.0338–0.0507] | 40% | +2.9% | 16.9% | 0 |
| sdv_gaussian_copula | 15 | 0.1338 [0.1281–0.1381] | 0% | +27.5% | 12.8% | 188 |
| stratified_bootstrap | 15 | 0.0450 [0.0419–0.0519] | 33.3% | +1.6% | 100% | 0 |
| true_law_sample | 15 | 0.0338 [0.0312–0.0426] | 67% | +0.4% | 16.3% | 0 |
| ctgan:base-300 | 15 | 0.1813 [0.1719–0.2025] | 0% | +45.2% | 11.5% | 122 |
| ctgan:log | 15 | 0.2037 [0.1438–0.2400] | 0% | +168.0% | 13.4% | 132 |
| ctgan:log+bs200 | 15 | 0.1663 [0.1531–0.2006] | 0% | +101.2% | 13.6% | 127 |
| ctgan:log+bs200+pac5 | 15 | 0.1500 [0.1350–0.1638] | 0% | +74.7% | 14.0% | 105 |

Paired differences vs empirical_quantile on identical dataset × seed cells (median):
strict Gaussian copula KS −0.0150 (cluster CI −0.0200…+0.0050), parametric lognormal
−0.0087 (−0.0162…−0.0062), stratified bootstrap −0.0075 (−0.0175…+0.0187), true-law −0.0175
(−0.0275…−0.0050), SDV +0.0862, CTGAN +0.1025…+0.1562. Max-abs-drift differences:
parametric n −0.03, bootstrap −0.001, true law −0.034, SDV +3.10, CTGAN +0.38…+1.50.

Reading:

- **CTGAN fails every gate** (0/15 for each config): KS 0.150–0.204, web drift +45…+168%,
  and 105–132 raw rule violations per sample before postprocessing (postprocessing clears
  them, but the generated rows were invalid).
- **CTGAN tuning directionally helps:** `log+bs200+pac5` vs `log+bs200` — lower KS in
  11/15 paired cells, lower max |drift| in 12/15, median paired KS improvement 0.0213,
  better median KS on all 3 datasets — yet still 0/15 gates. Tuning moves the needle but
  not enough for the acceptance criteria.
- **True-law samples pass 10/15 (67%)**. Decomposition of the five failures: 1 fails KS
  only, 3 fail drift only, 1 fails both; **4 of 5 violate the POS drift threshold**, only
  2 violate KS. Channel-level mean noise on the small POS population is the main rejection
  source, not merely the KS floor (800-row KS 0.034 for the true law is itself above the
  floor implied by the 0.05 gate).
- **Fitted lognormal vs empirical quantile:** parametric lognormal lowers KS in 12/15
  paired cells, lowers max |drift| in 8/15, and lowers exact-match share in 15/15; median
  KS 0.0413 vs 0.0475 (paired −0.0087, exploratory CI), median web drift +2.9% vs +11.7%,
  exact copies 16.9% vs 37.0% (true-law level 16.3%), equal gate pass (40%). For this
  schema the fitted per-channel lognormal is the strongest practical candidate; the KS
  margin is modest and its 40% gate pass equals the empirical sampler's.
- **Strict Gaussian copula** passes KS (0.0375) but fails drift (+32.5% web) → 0% gate;
  **SDV GaussianCopulaSynthesizer** is the weakest statistical baseline here (KS 0.1338,
  0% gate, median APP drift +327.9% / POS drift −63.7%, 188 raw rule violations per
  sample); **stratified bootstrap** passes 5/15 (33.3%) gates but copies 100% of amounts.
- **Separate axes:** fidelity (KS/drift), rule compliance (raw vs postprocessed violations)
  and value copying (exact match) rank methods differently — report them separately.
- **Limits:** 3 dataset clusters → cluster-bootstrap CIs are exploratory (27 ordered draws,
  10 multiplicity patterns); paired differences are descriptive, not superiority claims.
  Prefer more independent datasets over more seeds.

## 4. Analysis

1. **Marginal fit.** CTGAN missed KS<0.05 in **9/9 runs** at N=4000 (best 0.136, seed 7). Not catastrophic for exploration, disqualifying for anything gated. The copula gets marginals from the empirical quantile transform, so its in-sample KS is small — but 0.018 is not zero: with 4000 real vs 4000 synthetic rows, the KS noise floor itself is ≈0.030 (rev. 5).
2. **Correlation structure.** The web-cheque inflation (+62%…+228%) is the GAN's dominant failure mode here: it over-samples the middle of the amount range and misassigns channel conditional probabilities. The copula preserved the pos>web>app ordering and kept two of three channels inside ±11%.
3. **Hyperparameter effects indistinguishable from seed noise (rev. 3).** Config spread already includes seed noise (n=1 per config), so the honest claim is not "seed variance exceeds config variance" but "tuning effects cannot be distinguished from seed noise", and only directionally with n=3. Picking the best config from n=1 also suffers regression to the mean: the round-1 "best" (log+bs200, KS 0.180) scored 0.136–0.187 across seeds. The web-drift spreads are nearly equal (80 pp across 4 configs vs 83 pp across 3 seeds); KS spread is 0.026 (4 configs) / 0.030 (all 6) vs 0.051 (seeds). The tutorial's single-run demo format is structurally incapable of proving anything.
4. **Privacy — measured, not hand-waved (rev. 2).** Two findings:
   - The NN-distance fidelity proxy was inconclusive at 1 numeric + categorical schema (real-to-real nearest distance is also ~0). Rev. 6: the demo compared `<` against the 5%-quantile of `nn_r`, which is 0 because amounts repeat — exact copies were reported as 0% "leak". It now uses `<=` and reports exact amount matches separately at equal monetary precision: CTGAN 0.0% at float precision (14.825% after rounding to kopecks), independent log-normal draw 21.0% (19.3–21.9%), empirical copula 42.5% (measured in-sample, §4.4).
   - **Exact-match rate is high, and the mechanism is cent-rounding, not literal array lookup (rev. 3).** `np.quantile` interpolates linearly by default (it does not return array elements as such). Of the **42.5%** exact matches: 9.8 pp come from draws falling between equal neighbouring order statistics (3572 unique values among 4000 amounts; multiplicity up to 6), and 32.7 pp from linear interpolation between two distinct neighbours that, rounded to kopecks, snaps to one of them (16.6 pp left, 16.2 pp right; median neighbour gap 0.04–0.05 ₽). An independent draw from the same lognormal law, rounded to kopecks, matches a real amount **20.5%** of the time (19.3–21.7%, 20 repeats; per-channel parametric fit 20.6%; rev. 6 re-measure on the audit generator: 21.0%, 19.3–21.9%). So the empirical quantile adds ~22 pp over a ~20% rounding baseline. **A parametric marginal does not drive matches to zero** — the gate must compare the exact-match share against that baseline (plus a margin), especially for identifying columns; sums without a linking key are not personal data.
5. **First-moment gate is thin (rev. 2).** Mean-cheque-per-channel catches scale errors but not shape or rank errors; a rank-correlation (Spearman) or conditional-quantile drift check would catch failures mean-drift misses. Also, when this point was first written there was **no holdout**; rev. 4 added the 80/20 holdout and adversarial check (§3.5), while the tuning grid (§3.1–3.2) remains in-sample.
6. **Where CTGAN would win.** These results do not generalize: the tested schema is 3 features with a known channel→amount lognormal structure — near-ideal copula territory by construction. At 50k+ rows, many columns, nonlinear dependencies, CTGAN's conditional training exists for exactly that regime. **Scope label for every downstream citation: “small schema, synthetic ground truth” — not a general CTGAN verdict.** The comparison is also asymmetric: the copula baseline had one seed in the main grid (the 80/20 holdout came later, §3.5) and a binned conditional tailored to this schema; CTGAN got tutorial-level effort.
7. **The original 10-row snippet, run (rev. 3).** `CTGAN(epochs=50)` on the post's 10-row table does not crash. Across 5 seeds × 10 samples: negative amounts in 3/5 seeds (2, 7, 1; worst −73.55 ₽), pos count between 2 and 6 out of 10 (true mix 3/3/4), and zero exact matches with the ten source amounts. Claim 1 confirmed directly: at N=10 it memorizes nothing and produces invalid rows. Script: `docs/examples/ctgan_10rows_demo.py`.

## 5. Conclusions and recommendations

1. **For DWH test fixtures (our use case): use the fitted per-channel lognormal baseline** (empirical channel frequencies + per-channel lognormal amount marginals), then verify on the target schema. In the 150-run benchmark it is the strongest practical candidate: median KS 0.0413 and web drift +2.9% (gate pass 40%, equal to the empirical quantile), lower exact-match share in 15/15 paired runs — 16.9% vs 37.0%, essentially the independent true-law level (16.3%) — and 0 raw rule violations; ~0.1 s, no training infra. The empirical-quantile sampler is the fallback but retains the copying excess. **Do not use SDV `GaussianCopulaSynthesizer` on this schema without re-validating:** it failed every gate here (KS 0.1338, median APP drift +327.9%, POS −63.7%) and produced 188 raw rule violations per sample — the library fits a different marginal/copula on this mixed discrete–continuous pair. Re-measure exact-match share against an independent baseline, not against zero. Caveats: 3 datasets only; 40% gate pass for both lognormal and empirical quantile vs 67% for the true law (4/5 true-law failures are POS drift noise); CIs exploratory.
2. **Never ship a synthesizer without a quality gate.** The four metrics here (KS, TV, conditional-mean drift, NN-distance) form a minimum panel; thresholds must be declared pre-run, as in any SDD spec — this experiment was itself a one-day spec→measure→report loop.
3. **Seed-replicate (n≥3) before believing any tuning story.** One run per config is noise theater. (The n=3 seed comparison here shows the noise issue **directionally**; it is too small to quantify actual variance — the boxplots in `seed_vs_config.png` are illustrative, not estimates.)
4. **Tutorial hygiene** (applying to the original post): a working code snippet ≠ a working method; the honest demo unit for synthetic data is *config + metric panel + pass/fail*, not *install command + head -n 3*.
5. **Gate the generator on privacy, not only fidelity** (rev. 2): add max-exact-match-share (value copy) and, for real-adjacent data, a holdout-based memorization check to the panel in §2.2.

## 6. Reproduction & lessons

```bash
# env (once): uv venv py3.12 + torch-cpu + ctgan + matplotlib  → ~/opt/ctgan-venv
/home/openclaw/opt/ctgan-venv/bin/python scripts/ctgan_synth_demo.py     # writes raw + postprocessed CSVs
/home/openclaw/opt/ctgan-venv/bin/python scripts/audit_synth_rules.py    # business-rule audit + gate metrics
/home/openclaw/opt/ctgan-venv/bin/python scripts/holdout_check.py        # 80/20 holdout, regenerates holdout_results.json
SKIP_CTGAN=1 /home/openclaw/opt/ctgan-venv/bin/python scripts/ctgan_vs_copula.py
/home/openclaw/opt/ctgan-venv/bin/python scripts/plot_synth_results.py   # reads scripts/experiment_runs.json
```

Note (rev. 9/10): the multi-seed benchmark is complete — 150 runs across 3 datasets ×
5 seeds × 10 generator rows, including SDV `GaussianCopulaSynthesizer`, per-channel
lognormal and stratified bootstrap (`scripts/run_benchmark.py`; summary
`scripts/benchmark_summary.md`). Remaining open: more independent datasets for tighter
inference, and a single one-command driver.

Environment lessons recorded: system pip (py3.14, `--target`) timed out 3× on CPU torch; `uv` + Python 3.12 venv resolved everything in ~20 min. API drift confirmed live: `fit(discrete_columns=…)` is the real kwarg (the tutorial-era `categorical_columns` does not exist in 0.13; `generator_steps` removed; `multivariate_normal(..., size=)` must come from `rng`, not `scipy.stats`). Check signatures with `inspect` before running forwarded snippets.

## 7. Sources

- Forwarded post: @neuro_ready "Генерация синтетических табличных данных через CTGAN", 2026-12-19 (the claim under test)
- Xu et al., *Modeling Tabular Data using Conditional GAN* (CTGAN paper), NeurIPS 2019, arXiv:1907.00503 — method reference
- ctgan 0.13.0 docs/API (sdv-dev/CTGAN, MIT) — installed and signature-verified locally
- Our docs: `dwh-market-scan-2026-12.md` (governance-as-code theme), `sdd-dwh.md` (spec-gate discipline applied here as the acceptance panel)

## 8. Change log

| Rev | Date | Change |
|---|---|---|
| 10 | 2027-01-01 | Review 12 corrections: KS normalised to the exact k/n grid for equal n (one bootstrap run at 0.05 had passed via floating point; gate corrected, bootstrap pass 6/15 → 5/15 = 33.3%); validator re-checks stored gate classifications (`gate_mismatches` must be empty). True-law failure decomposition added (4/5 failures are POS drift, only 2 KS). §5 recommendation rewritten: fitted per-channel lognormal is the strongest candidate; SDV GaussianCopula rejected for this schema on measured evidence. CTGAN paired tuning findings added (pac5 vs bs200: 11/15 lower KS, 12/15 lower max drift, median ΔKS −0.0213). Docs synced (counts, rev references, completed benchmark). |
| 9 | 2027-01-01 | Robustness benchmark published: 150 runs (3 independent datasets 42/43/44 × 5 seeds 7/13/21/42/99 × 7 methods), 150/150 verified cells, 0 failures, 0 duplicate sample checksums, 0 postprocessing violations. SDV 2.2.1 now seeds its model RNG per run (default fixed 73251); results file fingerprint schema v2 with migration provenance; publication verification (config-derived expected cells, finite metrics, required fields) added. Results: CTGAN grid 0% gate (KS 0.150–0.204); true-law 67% gate; empirical quantile 40% gate with 37.0% exact matches; parametric lognormal 40% gate with 16.9% exact matches (paired KS vs empirical −0.0087, exploratory CI −0.0162…−0.0062); SDV Gaussian copula 0% gate, 188 raw violations; stratified bootstrap 100% exact copies. CIs exploratory (3 dataset clusters). |
| 8 | 2027-01-01 | Seventh review pass: runlog.record_run takes an exclusive flock on <file>.lock and replaces experiment_runs.json atomically (temp + fsync + os.replace), so parallel multi-seed writers cannot lose rows and an interrupted write cannot corrupt the file; ctgan_synth_tuned seeds NumPy and Torch for every configuration and records log_transform in the config; audit casts is_big through .where(valid, -1) so ±inf cannot raise; report §4 holdout wording and README reproduce order fixed. Unit tests: 12 (adds concurrency and inf-flag cases). |
| 7 | 2027-01-01 | Sixth review pass: exact-match reported at equal monetary precision — raw 0.0% (0 rows, float precision), postprocessed 14.825% (593 rows, rounded to kopecks), independent baseline 21.0% (19.3–21.9%); §3.6 corrected (rev. 6 repeated the raw 0% for the postprocessed sample). Remaining hardcoded thresholds replaced by gates.py imports (ctgan_synth_tuned, ctgan_vs_copula, copula_strict, holdout_check, plot_synth_results, demo NN quantile). Business-rule audit rejects non-finite amounts, zero amounts below MIN_AMOUNT=0.01, and is_big values other than 0/1. Smoke assertions use IS DISTINCT FROM so NULL cannot pass silently. Example SQL queries group by party_id, keep currency, use two-sided validity and a relative 30-day window. scripts/runlog.py persists each run's metrics with config, seed and sample checksum; demo/tuned/vs_copula/strict record automatically and the plot warns on checksum mismatch. Article AUC synced to 0.63/0.65 (copula 0.50–0.53). Unit tests: 9. |
| 6 | 2027-01-01 | Fifth review pass: FSL-DM SQL views fixed — v_party_360 fan-out (party 1: events 10→5, transaction total 54,100→12,050 debit / 15,000 credit), debit/credit kept per currency as jsonb maps, role validity checked on both bounds against current_date, v_daily_transactions grouped by currency; smoke test uses numeric variables and asserts the corrected totals. Business-rule audit of the committed CTGAN sample: 75 negative amounts (1.88%), 666 is_big mismatches (16.65%), 736 rows with any violation (18.4%); postprocessing (clip amount ≥ 0.01, derive is_big) clears all violations but the gate still fails (KS 0.2095). Gates centralised in scripts/gates.py (demo now 20%, not 25%); privacy proxy uses <= and reports exact matches (0.0% vs 21.0% baseline); holdout JSON regenerated next to the script (gate pass rates: empirical copula 2/5, parametric 0/1, CTGAN 0/3, true-law 1/3; CTGAN AUC 0.63/0.65 vs 0.68/0.64 with the asymmetric is_big feature); plots read scripts/experiment_runs.json — baseline-500ep app drift corrected from −2.7% (plot) / −8% (rev. 5) to −6.1% (measured); audit_synth_rules.py added. |
| 1 | 2026-12-19 | Original experiment report. |
| 5 | 2026-12-19 | Noise floor: 0.018 in-sample copula KS vs ≈0.030 sampling noise for 4000×4000; five-seed range restated as 0.009–0.018 across six runs; holdout wording softened (four of five seeds below 0.068, one at 0.071); decomposition rounded to 16.55/16.15 pp = 32.7; drift SE ≈10% on holdout; seed-rank instability added (seed 7 best in-sample, worst on holdout); baseline depends on n_train (20.5% at 4000 vs 15–18% at 3200); code snippet shows the z→bins usage; log-transform compared to base-300; run time fixed at batch 200. |
| 4 | 2026-12-19 | Holdout 80/20 (3200/800): empirical copula KS 0.028–0.071 on test (KS noise floor; 5% critical ≈0.068 for 800×800), exact-vs-train 35–43% vs 15–18% true-sample baseline; CTGAN seeds 7/13/21 fail (KS 0.106–0.243, web drift +45…+225%). Adversarial AUC (HistGB/logreg): copula 0.51/0.52, parametric 0.53/0.50, CTGAN 0.68/0.64. Parametric-marginal variant (per-channel lognormal, own implementation; SDV not run) removes value-copy excess (17.9%) but fidelity KS 0.063, pos drift +44% (n_pos=122, noisy). |
| 3 | 2026-12-19 | Second review of the Habr draft (Nikolay), corrections accepted: exact-match mechanism fixed (linear interpolation + cent rounding; 9.8 pp ties, 32.7 pp snapping; independent baseline 20.5%; per-channel parametric fit 20.6%) and “parametric marginals drive matches to zero” removed; copula described as inverse-transform sampler + binned conditional (unused MVN channel dimensions acknowledged); seed wording changed to “effects indistinguishable from seed noise”, config spread corrected (0.026 four / 0.030 six); copula 5-seed check added (KS 0.009–0.016); 10-row tutorial test added (5 seeds, negative amounts 3/5); claim-1 testing scope clarified; API claim softened; log-frequency wording fixed. |
| 2 | 2026-12-19 | Independent review (Mr. Slave) with four caveats, all accepted and folded in: (1) copula value-copying — quantified at 42.5% exact-match rate, promoted from hint to §4.4 finding, drives new recommendation §5.5 and parametric-marginals preference; (2) scope narrowed to “small schema” with explicit no-generalization label; (3) §4.5: first-moment-only gate limitation + no-holdout disclosure; (4) seed comparison relabeled directional/illustrative. Reviewer's agreement items (gate-before-runs, 9/9 CTGAN failure, seed≥config spread, existing privacy/scope caveats) unchanged. Review closed — rev. 2 approved. |

> **Note for the next measurement (updated in rev. 3):** 42.5% is the exact-match rate of *this empirical* copula only. A parametric-marginal generator will not drive it to zero: with amounts rounded to kopecks, an independent draw already matches ~20.5% of real amounts. Re-measure against that baseline (and on a holdout), not against zero; the empirical-quantile excess here is ~22 pp.

