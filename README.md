# CTGAN vs copulas for synthetic payments

**CTGAN passed 0 of 60 runs** on a three-column payment table. A strict Gaussian copula came much closer. It passed the overall amount check in 12 of 15 runs, yet missed at least one channel average in all 15.

We tested four CTGAN configurations and six baselines in **150 runs** on fully synthetic data. To pass, a sample had to meet two thresholds set in advance. The Kolmogorov–Smirnov (KS) distance between generated and held-out amounts had to be **below 0.05**, and the average payment had to differ by **less than 20% in every channel**.

[Results](#benchmark-results) · [Worked example](#how-a-good-overall-fit-can-hide-a-bad-channel-average) · [Reproduce](#reproduce-the-results) · [PostgreSQL demo](#postgresql-demo) · [Technical report](report.md) · [Статья на русском](article.md)

![All 150 runs grouped by dataset and generator seed. The independent reference passes 10 of 15, fitted lognormal and empirical quantile each pass 6, and bootstrap passes 5. Neither Gaussian copula nor any CTGAN configuration passes.](docs/figures/benchmark.png)

Each column pairs the same dataset and generator seed across methods. Read down a column to compare methods under the same conditions, or across a row to see how much the outcome changes with the seed.

**For this schema, start with a lognormal distribution fitted separately to each channel.** It tied the empirical quantile sampler at 6 passes out of 15, with far fewer amounts matching the training set (16.9% versus 37.0%). That fit benefits from knowing how these data were generated. Other payment tables may need a different model.

## Benchmark results

Each row summarizes 15 runs. A pass requires **both** checks in the **same run**. All other columns show medians. Lower KS means a closer overall fit. Web drift is signed, so +32.5% means the generated average web payment was too high.

| Method | Passed | KS ↓ | Web drift | Amounts seen in training | Invalid rows before repair¹ |
|:--|--:|--:|--:|--:|--:|
| Independent reference | 10/15 | 0.0338 | +0.45% | 16.3% | 0 |
| **Fitted lognormal** | **6/15** | **0.0413** | **+2.9%** | **16.9%** | **0** |
| Empirical quantile | 6/15 | 0.0475 | +11.7% | 37.0% | 0 |
| Stratified bootstrap | 5/15 | 0.0450 | +1.6% | 100% | 0 |
| Strict Gaussian copula | 0/15 | 0.0375 | +32.5% | 38.4% | 0 |
| SDV Gaussian copula | 0/15 | 0.1338 | +27.5% | 12.8% | 188 |
| CTGAN · default | 0/15 | 0.1813 | +45.2% | 11.5% | 122 |
| CTGAN · log | 0/15 | 0.2037 | +168.0% | 13.4% | 132 |
| CTGAN · log, batch 200 | 0/15 | 0.1663 | +101.2% | 13.6% | 127 |
| CTGAN · log, batch 200, pac 5 | 0/15 | 0.1500 | +74.7% | 14.0% | 105 |

¹ Counts are out of 800 generated rows. After applying the same [business rules](#what-row-repair-fixes) to every method, all 150 samples had zero invalid rows.

[Summary with quartiles and paired differences](scripts/benchmark_summary.md) · [Summary JSON](scripts/benchmark_summary.json) · [All 150 run records](scripts/benchmark_results.json)

### How a good overall fit can hide a bad channel average

Take the strict Gaussian copula on dataset **42**, generator seed **7**. The left panel shows the share of transactions at or below each amount. The largest vertical gap between the curves is just **2.25 percentage points**. The right panel splits the same payments by channel. The green band marks the allowed range.

![The synthetic and holdout cumulative distributions nearly overlap with KS 0.0225. Mean payments shift by +28.3% on web, −23.9% in app and −0.5% at point of sale.](docs/figures/copula-example.png)

For a web sales report, the difference would be **₽122.77 per payment instead of ₽95.65**. In the app, the error goes the other way, from ₽41.58 to ₽31.62. A check on amounts alone would accept this sample.

The [figure script](scripts/plot_readme.py) regenerates this sample and verifies its SHA-256 checksum against the published run before plotting it.

### Why the reference fails five times

The independent reference draws fresh payments using the exact probabilities and distributions that produced the source data. It gives a sense of how much variation to expect even when the generating process is known.

Only about 120 of the 800 holdout transactions are point-of-sale (POS) payments. A few large purchases can move the average substantially. **Four of the five reference failures exceeded the POS drift limit.** One run failed KS alone, three failed drift alone, and one failed both.

### What changes when you compare runs in pairs?

- **Fitted lognormal vs empirical quantile.** The lognormal had lower KS in 12 of 15 pairs, lower worst-channel drift in 8, and fewer exact amount matches in all 15. The median paired KS difference was −0.0087.
- **CTGAN tuning.** With log-transformed amounts and batches of 200, reducing `pac` from 10 to 5 improved KS in 11 of 15 pairs. Median KS fell on all three datasets. Even the best configuration missed the KS threshold in all 15 runs.
- **Two Gaussian copulas.** The strict implementation passed KS 12 times. SDV's `GaussianCopulaSynthesizer` passed it zero times and had median app drift of +327.9%. Their results differ enough that the implementation matters.

The five generator seeds reuse each dataset's holdout. There are only **three independent datasets**. The [cluster bootstrap intervals](scripts/benchmark_summary.md) resample those three datasets and are exploratory. More independent datasets would make the comparison stronger.

## Experiment design

All transactions come from [a known distribution](scripts/run_benchmark.py). No customer records are required. The table has three columns, `channel`, `amount` in RUB and `is_big`, which is 1 only when the amount exceeds ₽200.

| Channel | Sampling probability | Population median amount | Expected rows in an 800-row sample |
|:--|--:|--:|--:|
| Web | 55% | ₽60 | 440 |
| App | 30% | ₽25 | 240 |
| Point of sale | 15% | ₽400 | 120 |

Within each channel, the natural log of the amount has a normal distribution with standard deviation 0.9 and mean equal to the log of the channel median. Amounts are rounded to kopecks.

1. **Generate** three independent tables of 4,000 payments using seeds `42, 43, 44`.
2. **Split** each table once into 3,200 training and 800 holdout rows, preserving the channel proportions.
3. **Sample** 800 rows per method with each of five seeds, `7, 13, 21, 42, 99`. Ten methods × three datasets × five seeds gives 150 runs.
4. **Audit** the raw rows, apply the same repairs, then compare the repaired sample with the holdout. Measure exact amount matches against training separately.

### What the checks measure

| Check | Calculation | Decision |
|:--|:--|:--|
| Overall fit | KS distance, the largest gap between cumulative amount distributions | KS < 0.05 |
| Channel fit | Per channel, divide the generated mean by the holdout mean and subtract 1 | Absolute change < 20% in **each** channel |
| Channel mix | Total variation distance between channel frequencies | Reported separately |
| Amount overlap | Fraction of generated amounts found anywhere in the training amounts | Compare with independent draws |
| Row validity | Count rows with an invalid amount or an inconsistent flag, before and after repair | Publication requires zero after repair |

The [thresholds](scripts/gates.py) are strict. For two 800-row samples, a KS gap of 40/800 equals 0.05 and fails. The [evaluator](scripts/run_benchmark.py) converts the statistic to its exact sample grid before deciding. This matters for bootstrap on dataset 44, seed 7.

<details>
<summary><strong>How the generators differ</strong></summary>

| Method | How it generates a payment |
|:--|:--|
| Independent reference | Draw from the known source distribution without fitting. |
| Fitted lognormal | Estimate channel frequencies and the mean and standard deviation of log amounts within each channel. |
| Empirical quantile | Sample an amount from training quantiles, then draw a channel from the corresponding amount decile. The original article calls this method “copula.” |
| Stratified bootstrap | Draw channel counts from the fitted mix and resample training payments within each channel, with replacement. |
| Strict Gaussian copula | Fit a correlation between ranked amounts and a latent normal variable whose thresholds determine the channel. |
| SDV Gaussian copula | Fit SDV 2.2.1 to the table and set the fitted model's random state for each seed. |
| CTGAN | Train CTGAN 0.13.0 for 300 epochs on CPU. The four settings successively introduce `log1p(amount)`, a batch size of 200 and `pac=5`. The `pac` parameter controls how many rows the discriminator sees together. |

The empirical quantile sampler, strict Gaussian copula and SDV model are three separate implementations. See [the benchmark code](scripts/run_benchmark.py) and [technical report](report.md) for the fitting details.

</details>

## What row repair fixes

The original 500-epoch CTGAN demo saved **4,000 rows**. This separate experiment makes it possible to inspect the same transactions [before](scripts/synth_transactions.csv) and [after](scripts/synth_transactions_postprocessed.csv) repair.

| Data row | Channel | Raw amount | Raw flag | Repaired amount | Repaired flag |
|--:|:--|--:|--:|--:|--:|
| 1 | web | 55.47546… | 0 | 55.48 | 0 |
| 10 | web | 73.63132… | 1 | 73.63 | **0** |
| 45 | web | −7.09178… | 0 | **0.01** | 0 |

The [audit](scripts/audit_synth_rules.json) found 75 negative amounts and 666 inconsistent flags. Five rows had both problems, so **736 distinct rows** needed repair. Setting a minimum amount of ₽0.01, rounding to kopecks and recomputing `is_big` cleared every violation. KS stayed at **0.2095**.

Precision also changes the overlap measurement. At full floating-point precision, zero amounts matched the source. After rounding, **593 of 4,000 (14.825%)** matched. Independent draws at this sample size averaged 21.0%. In the 150-run benchmark, the independent reference matched a median of 16.3% against the smaller 3,200-row training set. This check compares amounts only. An equal amount can occur by chance, and the match rate alone cannot establish memorization or privacy.

## Reproduce the results

Run these commands from the repository root on Linux or macOS. The benchmark uses `fcntl` for file locking. The benchmark used Python 3.12 and CPU training.

### Check the published results without training

The audit, finalizer and figure scripts run without CTGAN, PyTorch or SDV. Use a temporary directory to keep the committed results intact.

```bash
git clone https://github.com/Xpehutta/ctgan-vs-copula.git
cd ctgan-vs-copula
python3 -m venv .venv
. .venv/bin/activate
python -m pip install numpy pandas scipy scikit-learn matplotlib

work=$(mktemp -d)
cp scripts/benchmark_results.json "$work/results.json"
python scripts/finalize_benchmark.py \
  --results "$work/results.json" --summary "$work/summary.json"
python scripts/audit_synth_rules.py
```

Look for **`VERIFICATION_OK`**. The finalizer checks the planned combinations, saved gate decisions, duplicate checksums, unresolved failures, postprocessing violations and paired comparisons. It recomputes summaries from the stored measurements. It does not retrain the models.

To rebuild the figures in [docs/figures](docs/figures) and run the [tests](tests), use the same environment. The SDV seed test skips when SDV is unavailable.

```bash
python scripts/plot_readme.py
python -m unittest discover -s tests -v
```

### Run a fresh benchmark

For training, use the [pinned dependencies](requirements.txt) in a compatible Python 3.12 environment. The `+cpu` PyTorch pin requires a matching wheel for your platform. The smoke run uses one dataset, one seed and two CTGAN epochs. It writes separate `benchmark_smoke_*` files.

```bash
python -m pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt
python scripts/run_benchmark.py --smoke
```

For all 150 runs, choose a new output directory. Running with the default paths would try to resume the committed experiment.

```bash
run=$(mktemp -d)
echo "$run"
python scripts/run_benchmark.py \
  --out "$run/results.json" --summary "$run/summary.json"
python scripts/finalize_benchmark.py \
  --results "$run/results.json" --summary "$run/summary.json"
```

To resume, reuse the same paths and settings. The runner skips successful combinations and retries missing ones. A configuration fingerprint prevents mixing incompatible runs. For a smaller comparison, add `--split-seeds 42 --seeds 7,13` to the runner and use a fresh directory.

<details>
<summary><strong>Original experiments, samples and article figures</strong></summary>

The early experiments use different sample sizes and seeds from the 150-run benchmark. For example, the original empirical quantile result of KS 0.018 compares full samples. The benchmark median of 0.0475 compares against unseen holdout rows.

| Explore | Code and artifacts |
|:--|:--|
| Original tutorial and baseline | [10-row tutorial](scripts/ctgan_10rows_demo.py) · [500-epoch demo](scripts/ctgan_synth_demo.py) · [Row audit](scripts/audit_synth_rules.py) |
| Tuning and seed variation | [Tuning grid](scripts/ctgan_synth_tuned.py) · [Seed comparison](seed_vs_config.png) · [Run log](scripts/experiment_runs.json) · [Logging code](scripts/runlog.py) |
| Two hand-built baselines | [Empirical quantile](scripts/ctgan_vs_copula.py) · [Strict Gaussian copula](scripts/copula_strict.py) |
| Earlier holdout and classifier checks | [Script](scripts/holdout_check.py) · [Results and AUC](scripts/holdout_results.json) |
| Article illustrations | [Overview](synth_results.png) · [Cumulative distributions](ecdf_ks.png) · [Amount overlap](value_copy.png) · [Plot scripts](scripts/plot_synth_results.py) and [additional figures](scripts/plot_habr_figs.py) |

The original training scripts can replace tracked samples and update `experiment_runs.json`. Use a separate checkout if you want to keep those artifacts unchanged.

</details>

## PostgreSQL demo

For **analytics and reporting**, start with the [persistent pre-production database](fsldm/preprod/README.md).
It links 1,000 retail customers to 50 employers and 60,000 events, with monthly
balances, payroll and peer transfers. The [example SQL](fsldm/preprod/examples.sql)
traces each payment from a customer statement to the portfolio totals.

For a fresh Ubuntu server, follow the [implementation checklist](fsldm/preprod/IMPLEMENTATION.md).
Download the [interactive checklist](docs/deployment/payments-implementation.html)
or [full Linux manual](docs/deployment/payments-linux-manual.html) using GitHub’s
**Download raw file** button and open the HTML locally. The interactive checklist
includes the deployment archive and checksum.

<details>
<summary>Build the deployment archive from this checkout</summary>

Run these commands at the repository root on Linux or macOS. Git packages the
committed source files only. Local credentials, CSVs and backups stay on the host.

```bash
git archive --format=tar.gz --prefix=payments-kit/ -o payments-preprod-linux.tar.gz HEAD \
  fsldm/preprod fsldm/sql/01_schema.sql fsldm/synthetic/generate_synthetic.py \
  fsldm/synthetic/copy_synthetic.sql fsldm/synthetic/validate_synthetic.sql
if command -v sha256sum >/dev/null; then
  sha256sum payments-preprod-linux.tar.gz > payments-preprod-linux.tar.gz.sha256
else
  shasum -a 256 payments-preprod-linux.tar.gz > payments-preprod-linux.tar.gz.sha256
fi
```

</details>

The [FSL-DM example](fsldm/README.md) extends the payment data into 12 linked tables for parties, accounts, products, campaigns and events. Its generator uses the known source parameters. The default [generation report](fsldm/synthetic/generation_report.json) covers **60,000 events**, including 55,200 transactions.

[Entity relationship diagram](fsldm/er_diagram.png) · [Schema](fsldm/sql/01_schema.sql) · [Example queries](fsldm/sql/03_queries.sql) · [CSV generator](fsldm/synthetic/generate_synthetic.py)

For the small demo database with 10 events, run Docker Compose from the repository root.

```bash
cd fsldm
docker compose up -d --build --wait
docker compose run --rm smoke
docker compose down
```

For the 60,000-event dataset, follow the [full loading instructions](fsldm/README.md#synthetic-data-for-the-full-schema) in a dedicated database. The schema script drops the existing `fsl` schema. The CSV loader replaces all 12 tables and validates them in one transaction.

## License

No license has been selected.
