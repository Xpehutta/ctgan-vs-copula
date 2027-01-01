"""Rebuild the two README figures from the published benchmark and one verified replay."""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from matplotlib.ticker import PercentFormatter
import numpy as np

import run_benchmark as benchmark

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs" / "figures"
INK, MUTED, GRID = "#122e45", "#49647a", "#dce6ec"
TEAL, ORANGE, BLUE = "#00766a", "#b7471d", "#2358ad"
METHODS = {
    "true_law_sample": "Independent reference",
    "parametric_lognormal": "Fitted lognormal",
    "empirical_quantile": "Empirical quantile",
    "stratified_bootstrap": "Stratified bootstrap",
    "strict_gaussian_copula": "Strict Gaussian copula",
    "sdv_gaussian_copula": "SDV Gaussian copula",
    "ctgan:base-300": "CTGAN · default",
    "ctgan:log": "CTGAN · log",
    "ctgan:log+bs200": "CTGAN · log, batch 200",
    "ctgan:log+bs200+pac5": "CTGAN · log, batch 200, pac 5",
}


def save(fig, name):
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / name, dpi=160, facecolor="white")
    plt.close(fig)


def matrix(runs, cfg):
    """Show the two individual gate decisions for every dataset and seed."""
    fig = plt.figure(figsize=(12, 6.55))
    ax = fig.add_axes([0, 0, 1, 1], xlim=(0, 1200), ylim=(655, 0))
    ax.axis("off")

    def label(x, y, s, size=12, color=INK, bold=False, align="left"):
        ax.text(x, y, s, fontsize=size, color=color, va="center", ha=align,
                weight="bold" if bold else "normal")

    def cell(x, y, ks_bad, drift_bad):
        mark, bg, fg = {
            (False, False): ("✓", TEAL, "white"),
            (True, False): ("K", "#dbeafe", BLUE),
            (False, True): ("D", "#ffead9", ORANGE),
            (True, True): ("×", "#e9edf2", MUTED),
        }[ks_bad, drift_bad]
        ax.add_patch(FancyBboxPatch((x - 19, y - 16), 38, 32, boxstyle="round,pad=0,rounding_size=5",
                                    linewidth=0, facecolor=bg))
        label(x, y, mark, 14 if mark in "✓×" else 11, fg, True, "center")

    label(32, 39, "Which runs passed both checks?", 19, bold=True)
    for x, flags, text in [(50, (0, 0), "Passed"), (245, (1, 0), "KS failed"),
                           (475, (0, 1), "Channel drift failed"), (840, (1, 1), "Both failed")]:
        cell(x, 91, *flags)
        label(x + 32, 91, text, 12)
    splits, seeds = cfg["split_seeds"], cfg["seeds"]
    label(32, 163, "Method", bold=True)
    label(1127, 163, "Passed", bold=True, align="center")
    for j, split in enumerate(splits):
        x = 373 + j * 235
        label(x + 88, 136, f"Dataset {split}", 12, INK, True, "center")
        for i, seed in enumerate(seeds):
            label(x + i * 44, 165, seed, 10.5, MUTED, align="center")
    for y in (184, 231, 456):
        ax.plot([32, 1168], [y, y], color=GRID, lw=1)
    for k, (method, name) in enumerate(METHODS.items()):
        y = 207 + 43 * k + 10 * (k > 0) + 10 * (k > 5)
        label(32, y, name, 11.6)
        total = 0
        for j, split in enumerate(splits):
            for i, seed in enumerate(seeds):
                r = runs[method, split, seed]
                ks_bad = r["ks"] >= cfg["ks_max"]
                drift_bad = max(map(abs, r["drift"].values())) >= cfg["drift_max"]
                if r["gate_pass"] != (not ks_bad and not drift_bad):
                    raise ValueError(f"Inconsistent gate decision for {r['name']}")
                cell(373 + j * 235 + i * 44, y, ks_bad, drift_bad)
                total += r["gate_pass"]
        label(1127, y, f"{total} / {len(splits) * len(seeds)}", 12,
              TEAL if total else MUTED, True, "center")
    save(fig, "benchmark.png")


def example(r, cfg):
    """Replay the same strict Gaussian copula draw used in the published comparison."""
    train, test = benchmark.split_dataset(r["split_seed"])
    syn = benchmark.strict_copula(train, len(test), r["seed"])
    if benchmark.frame_sha256(syn) != r["sample_sha256"]:
        raise ValueError("The replayed sample differs from the published sample.")
    fig, (left, right) = plt.subplots(1, 2, figsize=(12, 4.65))
    fig.subplots_adjust(left=.085, right=.97, top=.72, bottom=.21, wspace=.34)
    fig.text(.028, .887, "Strict Gaussian copula", fontsize=19, color=INK, weight="bold")
    fig.text(.97, .887, f"Dataset {r['split_seed']}   /   Seed {r['seed']}   /   {len(test)} rows per sample",
             fontsize=12, color=MUTED, ha="right")
    for ax in (left, right):
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0, pad=8, colors=MUTED, labelsize=11)
        ax.set_axisbelow(True)
    passed = r["ks"] < cfg["ks_max"]
    mark = "✓" if passed else "×"
    left.set_title(f"Overall amounts   ·   KS {r['ks']:.4f}   {mark}", loc="left", fontsize=13,
                   color=TEAL if passed else ORANGE, weight="bold", pad=15)
    for df, name, color, style in [(test, "Holdout", INK, "-"), (syn, "Synthetic", TEAL, "--")]:
        left.step(np.sort(df.amount), np.arange(1, len(df) + 1) / len(df), where="post",
                  color=color, label=name, lw=2.2, ls=style)
    left.set_xscale("log")
    left.set_xticks([1, 10, 100, 1000, 10000], ["1", "10", "100", "1,000", "10,000"])
    left.set_xlim(.7, 11500)
    left.tick_params(which="minor", bottom=False)
    left.set_ylim(0, 1.02)
    left.set_yticks([0, .25, .5, .75, 1])
    left.yaxis.set_major_formatter(PercentFormatter(1))
    left.grid(axis="y", color=GRID)
    left.set_xlabel("Amount in RUB (log scale)", color=MUTED, labelpad=11, fontsize=11)
    left.legend(loc="lower right", frameon=False, labelcolor=INK, fontsize=11)
    limit = cfg["drift_max"]
    outside = sum(abs(v) >= limit for v in r["drift"].values())
    right.set_title(f"Channel means   ·   {outside} outside the limit", loc="left", fontsize=13,
                    color=ORANGE if outside else TEAL, weight="bold", pad=15)
    right.axvspan(-limit, limit, color="#e2f4ee")
    right.axvline(0, color=MUTED, lw=1)
    for x in (-limit, limit):
        right.axvline(x, color=TEAL, ls="--", lw=1)
    for y, channel in enumerate(("pos", "app", "web")):
        v = r["drift"][channel]
        color = ORANGE if abs(v) >= limit else TEAL
        right.barh(y, v, color=color, height=.28)
        right.scatter(v, y, color=color, s=48, zorder=3)
        side = 1 if v > 0 or abs(v) < .02 else -1
        right.text(v + side * .025, y, f"{v:+.1%}", ha="left" if side > 0 else "right",
                   va="center", fontsize=11, color=color, weight="bold")
    right.set_yticks([0, 1, 2], ["POS", "App", "Web"])
    right.set_ylim(-.5, 2.5)
    right.set_xlim(-.46, .46)
    right.set_xticks([-.4, -limit, 0, limit, .4])
    right.xaxis.set_major_formatter(PercentFormatter(1))
    right.set_xlabel("Mean change from holdout", color=MUTED, labelpad=11, fontsize=11)
    save(fig, "copula-example.png")


if __name__ == "__main__":
    data = json.loads((HERE / "benchmark_results.json").read_text(encoding="utf-8"))
    cfg = data["experiment_config"]
    runs = {(r["config_name"], r["split_seed"], r["seed"]): r for r in data["runs"]}
    if (len(cfg["split_seeds"]) != 3 or len(cfg["seeds"]) != 5
            or len(runs) != len(data["runs"]) or len(runs) != 150):
        raise ValueError("Expected the complete 150-run benchmark")
    matrix(runs, cfg)
    example(runs["strict_gaussian_copula", 42, 7], cfg)
