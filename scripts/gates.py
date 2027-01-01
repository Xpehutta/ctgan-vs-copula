#!/usr/bin/env python3
"""gates.py — single source of truth for quality gates and business rules.

Review 2027-01-01: thresholds lived in every script (demo accepted 25% POS drift
while the declared gate is 20%; plots hard-coded metrics and gate lines).
Import from here instead of re-typing numbers.
"""

# --- declared acceptance gates (report.md §2.2) ---------------------------
KS_MAX = 0.05          # KS(amount, real vs synth) must be < 0.05
DRIFT_MAX = 0.20       # |mean-cheque drift| per channel must be < 20%
TV_MAX = None          # TV(channel, is_big) reported, no gate

# --- business rules of the synthetic "bank transaction" schema ------------
BIG_THRESHOLD = 200.0  # is_big == (amount > 200)
MIN_AMOUNT = 0.01      # a transaction amount is strictly positive

# --- privacy proxy ---------------------------------------------------------
NN_QUANTILE = 0.05     # share of synth rows closer than the 5% real-to-real NN


def passes_gates(ks, drifts):
    """Return True iff KS and every channel drift are inside the gates."""
    return bool(ks < KS_MAX and all(abs(d) < DRIFT_MAX for d in drifts.values()))
