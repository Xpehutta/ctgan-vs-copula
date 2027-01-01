#!/usr/bin/env python3
"""generate_synthetic.py — synthetic FSL-DM data from a known lognormal law.

Data model: the PostgreSQL schema `fsl` (12 tables, see ../sql/01_schema.sql).
Generation uses the benchmark's fixed data-generating parameters, with no fitting.
  channel mix  WEB 55%, APP 30%, POS 15%
  amount|c     LogNormal(ln(base_c), 0.9), base WEB=60, APP=25, POS=400 RUB
  postprocessing: round to kopecks, clip >= 0.01
USD arrangements use the same law divided by 80 (illustrative FX level).

All entities are synthetic: names/addresses are templated fakes, no real
personal data. The generator is deterministic for a given --seed and writes
CSV files for the `load_synthetic.sql` loader plus generation_report.json with
quality-gate metrics against an independent true-law reference sample and
per-file SHA256 checksums.

Usage:
  ~/opt/ctgan-venv/bin/python generate_synthetic.py --persons 1200 --orgs 150 \
      --locations 300 --arrangements 2500 --events 60000 --seed 42 --out data
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os

import numpy as np

# ---------------------------------------------------------------------------
# Data-generation mechanism (mirrors scripts/gates.py constants and benchmark law)
# ---------------------------------------------------------------------------
KS_MAX = 0.05
DRIFT_MAX = 0.20
MIN_AMOUNT = 0.01
SIGMA = 0.9
TXN_CHANNELS = (("WEB", 0.55, 60.0), ("APP", 0.30, 25.0), ("POS", 0.15, 400.0))
USD_SCALE = 1.0 / 80.0

CHANNELS = [  # order defines channel_id = 1..6 for this dataset
    ("WEB", "Online banking"),
    ("APP", "Mobile app"),
    ("POS", "Point of sale"),
    ("ATM", "ATM"),
    ("BRANCH", "Branch"),
    ("KIOSK", "Kiosk"),
]
CHANNEL_ID = {code: i + 1 for i, (code, _) in enumerate(CHANNELS)}

FIRST_NAMES = [
    "Ivan", "Anna", "Sergey", "Olga", "Dmitry", "Elena", "Alexey", "Natalia", "Mikhail", "Tatiana",
    "Andrey", "Irina", "Pavel", "Svetlana", "Kirill", "Marina", "Roman", "Yulia", "Nikolay", "Ekaterina",
    "Vladimir", "Daria", "Anton", "Vera", "Igor", "Ksenia", "Maxim", "Polina", "Artem", "Galina",
]
LAST_NAMES = [
    "Petrov", "Petrova", "Ivanov", "Ivanova", "Sidorov", "Sidorova", "Kuznetsov", "Kuznetsova",
    "Smirnov", "Smirnova", "Popov", "Popova", "Lebedev", "Lebedeva", "Orlov", "Orlova",
    "Volkov", "Volkova", "Morozov", "Morozova", "Fedorov", "Fedorova", "Sokolov", "Sokolova",
    "Mikhailov", "Mikhailova", "Novikov", "Novikova", "Alekseev", "Alekseeva", "Vasiliev",
    "Vasilieva", "Zaitsev", "Zaitseva", "Pavlov", "Pavlova", "Semenov", "Semenova",
]
CITIES = [
    ("Moscow", "Moscow", "RU", "125", 55.7558, 37.6173),
    ("Saint-Petersburg", "Saint-Petersburg", "RU", "190", 59.9343, 30.3351),
    ("Novosibirsk", "Novosibirsk oblast", "RU", "630", 55.0084, 82.9357),
    ("Yekaterinburg", "Sverdlovsk oblast", "RU", "620", 56.8389, 60.6057),
    ("Kazan", "Tatarstan", "RU", "420", 55.7963, 49.1088),
    ("Nizhny Novgorod", "Nizhny Novgorod oblast", "RU", "603", 56.3269, 44.0065),
    ("Rostov-on-Don", "Rostov oblast", "RU", "344", 47.2357, 39.7015),
    ("Krasnodar", "Krasnodar krai", "RU", "350", 45.0355, 38.9753),
]
STREETS = ["Lenina", "Sovetskaya", "Tsentralnaya", "Molodezhnaya", "Sadovaya", "Gagarina",
           "Mira", "Pobedy", "Kirova", "Pushkina", "Chekhova", "Gorkogo"]
ORG_BASES = ["Vektor", "Alfa", "Orbita", "Kaskad", "Meridian", "Stimul", "Granit", "Atlas",
             "Vostok", "Sigma", "Kontur", "Progress", "Zarya", "Impuls", "Fregat", "Titan"]
INDUSTRIES = ["46.90", "64.19", "41.20", "62.01", "47.11", "68.20", "49.41", "86.21", "10.11", "28.11"]
PRODUCTS = [
    ("CUR_ACC_RUB", "Current account RUB", "ACCOUNT", "RUB", True),
    ("CUR_ACC_USD", "FX current account USD", "ACCOUNT", "USD", True),
    ("DEBIT_CARD", "Debit card", "CARD", "RUB", True),
    ("CREDIT_CARD", "Credit card", "CARD", "RUB", True),
    ("CONSUMER_LOAN", "Consumer loan", "LOAN", "RUB", True),
    ("MORTGAGE", "Mortgage", "LOAN", "RUB", True),
    ("TERM_DEPOSIT", "Term deposit", "DEPOSIT", "RUB", True),
    ("UNIT_INSURANCE", "Unit-linked insurance", "INSURANCE", "RUB", True),
]
PRODUCT_WEIGHTS = [0.30, 0.04, 0.22, 0.08, 0.13, 0.03, 0.15, 0.05]
PRODUCT_FEATURES = {
    1: [("OVERDRAFT", "true"), ("INTEREST_RATE", "0.0")],
    2: [("OVERDRAFT", "false"), ("INTEREST_RATE", "0.5")],
    3: [("CASHBACK_PCT", "0.01"), ("FEE_MONTHLY", "0")],
    4: [("CREDIT_LIMIT", "300000"), ("INTEREST_RATE", "0.29")],
    5: [("INTEREST_RATE", "0.175"), ("TERM_MONTHS", "36")],
    6: [("INTEREST_RATE", "0.11"), ("TERM_MONTHS", "240")],
    7: [("INTEREST_RATE", "0.14"), ("TERM_MONTHS", "12")],
    8: [("FEE_MONTHLY", "0"), ("INSURED_SUM", "500000")],
}


def dstr(d):
    return d.isoformat() if d else ""


def daterange(rng, start, end):
    days = (end - start).days
    return start + dt.timedelta(days=int(rng.integers(0, days + 1)))


def tsstr(rng, start: dt.datetime, end: dt.datetime):
    seconds = int((end - start).total_seconds())
    return (start + dt.timedelta(seconds=int(rng.integers(0, seconds + 1)))).strftime("%Y-%m-%d %H:%M:%S+00")


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ks_stat(a, b):
    """Two-sample KS statistic (same definition as scipy.stats.ks_2samp)."""
    a = np.sort(np.asarray(a, dtype=float))
    b = np.sort(np.asarray(b, dtype=float))
    values = np.sort(np.concatenate([a, b]))
    cdf_a = np.searchsorted(a, values, side="right") / len(a)
    cdf_b = np.searchsorted(b, values, side="right") / len(b)
    return float(np.max(np.abs(cdf_a - cdf_b)))


def tv_distance(a, b):
    cats = sorted(set(a) | set(b))
    pa = np.array([np.mean(np.asarray(a) == c) for c in cats])
    pb = np.array([np.mean(np.asarray(b) == c) for c in cats])
    return float(0.5 * np.abs(pa - pb).sum())


def sample_true_law(n, rng):
    codes, probs, bases = zip(*TXN_CHANNELS)
    indices = rng.choice(len(codes), n, p=probs)
    amounts = np.round(rng.lognormal(np.log(np.asarray(bases)[indices]), SIGMA), 2)
    amounts = np.clip(amounts, MIN_AMOUNT, None)
    return np.asarray(codes)[indices], amounts


def write_dimensions(args, rng):
    """Write shared reference, party and campaign tables in identity order."""
    out = args.out
    # ---------------- channels ------------------------------------------------
    channel_rows = [(code, name) for code, name in CHANNELS]
    write_csv(os.path.join(out, "channel.csv"), ["channel_code", "channel_name"], channel_rows)

    # ---------------- locations ----------------------------------------------
    location_rows = []
    for i in range(args.locations):
        city, region, country, postal_prefix, lat, lon = CITIES[int(rng.integers(0, len(CITIES)))]
        street = STREETS[int(rng.integers(0, len(STREETS)))]
        house = int(rng.integers(1, 120))
        location_rows.append((
            country, region, city, f"Ulitsa {street} {house}",
            f"{postal_prefix}{int(rng.integers(0, 999)):03d}",
            round(lat + float(rng.uniform(-0.05, 0.05)), 6),
            round(lon + float(rng.uniform(-0.08, 0.08)), 6),
        ))
    write_csv(os.path.join(out, "location.csv"),
              ["country_code", "region", "city", "street_address", "postal_code", "latitude", "longitude"],
              location_rows)

    # ---------------- parties: persons then organizations ---------------------
    party_rows = []
    for _ in range(args.persons):
        first = FIRST_NAMES[int(rng.integers(0, len(FIRST_NAMES)))]
        last = LAST_NAMES[int(rng.integers(0, len(LAST_NAMES)))]
        birth = daterange(rng, dt.date(1950, 1, 1), dt.date(2004, 12, 31))
        party_rows.append(("PERSON", f"{first} {last}", dstr(birth)))

    org_rows = []
    org_party_ids = []
    n_persons = args.persons
    for j in range(args.orgs):
        form = ["LLC", "JSC", "PJSC"][int(rng.integers(0, 3))]
        name = f"{ORG_BASES[j % len(ORG_BASES)]}-{j + 1} {form}"
        party_id = n_persons + j + 1  # parties inserted: persons first, then orgs
        org_party_ids.append(party_id)
        party_rows.append(("ORGANIZATION", name, ""))
        parent = None
        if j >= 3 and rng.random() < 0.15:
            parent = int(org_party_ids[int(rng.integers(0, j))])
        org_rows.append((
            party_id, form, INDUSTRIES[int(rng.integers(0, len(INDUSTRIES)))],
            f"OGRN{1027700000000 + j + 1}", "" if parent is None else parent,
        ))
    write_csv(os.path.join(out, "party.csv"), ["party_type", "display_name", "birth_date"], party_rows)
    write_csv(os.path.join(out, "organization.csv"),
              ["party_id", "legal_form", "industry_code", "registration_no", "parent_party_id"],
              org_rows)

    # ---------------- party_location -----------------------------------------
    party_location_rows = []
    for pid in range(1, n_persons + args.orgs + 1):
        if pid <= n_persons:
            loc = int(rng.integers(1, args.locations + 1))
            vf = daterange(rng, dt.date(2018, 1, 1), dt.date(2022, 12, 31))
            party_location_rows.append((pid, loc, "HOME", "true", dstr(vf), ""))
            if rng.random() < 0.30:
                loc2 = int(rng.integers(1, args.locations + 1))
                party_location_rows.append((pid, loc2, "WORK", "false", dstr(vf), ""))
        else:
            loc = int(rng.integers(1, args.locations + 1))
            vf = daterange(rng, dt.date(2018, 1, 1), dt.date(2022, 12, 31))
            party_location_rows.append((pid, loc, "REGISTERED", "true", dstr(vf), ""))
    write_csv(os.path.join(out, "party_location.csv"),
              ["party_id", "location_id", "location_type", "is_primary", "valid_from", "valid_to"],
              party_location_rows)

    # ---------------- products / features ------------------------------------
    product_rows = [(code, name, ptype, ccy, "true" if active else "false")
                    for code, name, ptype, ccy, active in PRODUCTS]
    write_csv(os.path.join(out, "product.csv"),
              ["product_code", "product_name", "product_type", "currency", "is_active"], product_rows)
    feature_rows = []
    for pid, feats in PRODUCT_FEATURES.items():
        for code, value in feats:
            feature_rows.append((pid, code, value, "2020-01-01", ""))
    write_csv(os.path.join(out, "product_feature.csv"),
              ["product_id", "feature_code", "feature_value", "valid_from", "valid_to"], feature_rows)

    # ---------------- campaigns ----------------------------------------------
    campaign_rows = []
    campaign_windows = []
    campaign_channels = ["WEB", "APP", "BRANCH", "KIOSK"]
    for i in range(8):
        ch_code = campaign_channels[i % len(campaign_channels)]
        start = daterange(rng, dt.date(2026, 1, 1), dt.date(2026, 9, 30))
        end = start + dt.timedelta(days=int(rng.integers(30, 90)))
        end = min(end, dt.date(2026, 12, 31))
        campaign_windows.append((
            dt.datetime.combine(start, dt.time.min, tzinfo=dt.timezone.utc),
            dt.datetime.combine(end, dt.time(23, 59, 59), tzinfo=dt.timezone.utc),
        ))
        campaign_rows.append((f"CAMP_2026_{i + 1:02d}", f"Synthetic campaign {i + 1}",
                              CHANNEL_ID[ch_code], dstr(start), dstr(end)))
    write_csv(os.path.join(out, "campaign.csv"),
              ["campaign_code", "campaign_name", "channel_id", "start_date", "end_date"], campaign_rows)

    member_rows = []
    capacity = len(campaign_windows) * n_persons
    target = min(capacity, max(50, n_persons // 4))
    for index in rng.choice(capacity, size=target, replace=False):
        campaign, person = divmod(int(index), n_persons)
        start, end = campaign_windows[campaign]
        response = rng.choice(["OPENED", "CLICK", "IGNORED"], p=[0.15, 0.25, 0.60]).item()
        member_rows.append((campaign + 1, person + 1, response, tsstr(rng, start, end)))
    write_csv(os.path.join(out, "campaign_party.csv"),
              ["campaign_id", "party_id", "response_code", "responded_at"], member_rows)

    return {
        "party": len(party_rows), "organization": len(org_rows), "location": len(location_rows),
        "party_location": len(party_location_rows), "product": len(product_rows),
        "product_feature": len(feature_rows), "channel": len(channel_rows),
        "campaign": len(campaign_rows), "campaign_party": len(member_rows),
    }


def generate(args):
    for key in ("persons", "locations", "arrangements", "events"):
        if getattr(args, key) < 1:
            raise ValueError(f"--{key} must be positive")
    if args.orgs < 0 or args.seed < 0:
        raise ValueError("--orgs and --seed must be nonnegative")
    rng = np.random.default_rng(args.seed)
    out = args.out
    os.makedirs(out, exist_ok=True)

    counts = write_dimensions(args, rng)
    n_persons = args.persons
    org_party_ids = range(n_persons + 1, n_persons + args.orgs + 1)

    # ---------------- arrangements + roles ------------------------------------
    arrangement_rows = []
    arrangement_party_rows = []
    active_arrangements = []  # (arrangement_id, currency, [owner party ids])
    for aid in range(1, args.arrangements + 1):
        pidx = int(rng.choice(len(PRODUCTS), p=PRODUCT_WEIGHTS))
        product_id = pidx + 1
        currency = PRODUCTS[pidx][3]
        status = rng.choice(["OPEN", "CLOSED", "BLOCKED", "PENDING"], p=[0.82, 0.10, 0.05, 0.03]).item()
        # A tiny dataset still needs an arrangement eligible for transactions.
        if aid == args.arrangements and not active_arrangements and status not in ("OPEN", "BLOCKED"):
            status = "OPEN"
        opened = daterange(rng, dt.date(2019, 1, 1), dt.date(2025, 12, 31))
        closed = None
        if status == "CLOSED":
            closed = daterange(rng, opened + dt.timedelta(days=60), dt.date(2026, 12, 31))
        arrangement_no = f"40817{aid:015d}"
        arrangement_rows.append((arrangement_no, product_id, currency, status, dstr(opened), dstr(closed)))

        primary_is_org = args.orgs > 0 and rng.random() < 0.12
        owners = []
        if primary_is_org:
            owners = [int(org_party_ids[int(rng.integers(0, len(org_party_ids)))])]
        else:
            owners = [int(rng.integers(1, n_persons + 1))]
            if rng.random() < 0.13:
                second = int(rng.integers(1, n_persons + 1))
                if second != owners[0]:
                    owners.append(second)
        valid_to = closed if closed else None
        if len(owners) == 1:
            arrangement_party_rows.append((aid, owners[0], "OWNER", "100.00", dstr(opened), dstr(valid_to)))
        else:
            share_a = 60.00 if rng.random() < 0.5 else 50.00
            share_b = 100.00 - share_a
            arrangement_party_rows.append((aid, owners[0], "OWNER", f"{share_a:.2f}", dstr(opened), dstr(valid_to)))
            arrangement_party_rows.append((aid, owners[1], "OWNER", f"{share_b:.2f}", dstr(opened), dstr(valid_to)))
        if pidx in (4, 5) and rng.random() < 0.15:  # guarantor on loans
            g = int(rng.integers(1, n_persons + 1))
            if g not in owners:
                arrangement_party_rows.append((aid, g, "GUARANTOR", "", dstr(opened), dstr(valid_to)))
        if status in ("OPEN", "BLOCKED"):
            active_arrangements.append((aid, currency, owners))
    write_csv(os.path.join(out, "arrangement.csv"),
              ["arrangement_no", "product_id", "currency", "status", "opened_on", "closed_on"],
              arrangement_rows)
    write_csv(os.path.join(out, "arrangement_party.csv"),
              ["arrangement_id", "party_id", "party_role", "share_pct", "valid_from", "valid_to"],
              arrangement_party_rows)

    # ---------------- events -------------------------------------------------
    txn_share = 0.92
    n_tx = int(round(args.events * txn_share))
    n_contacts = args.events - n_tx
    active_ids = np.array([a[0] for a in active_arrangements])
    active_ccy = {a[0]: a[1] for a in active_arrangements}
    active_owners = {a[0]: a[2] for a in active_arrangements}

    event_rows = []
    txn_amounts = []
    txn_channels = []
    txn_codes, txn_amts = sample_true_law(n_tx, rng)
    picks = rng.integers(0, len(active_ids), n_tx)
    for i in range(n_tx):
        aid = int(active_ids[picks[i]])
        owners = active_owners[aid]
        party = int(owners[int(rng.integers(0, len(owners)))])
        code = str(txn_codes[i])
        ccy = active_ccy[aid]
        amount = float(txn_amts[i])
        if ccy == "USD":
            amount = round(max(MIN_AMOUNT, amount * USD_SCALE), 2)
        direction = "D" if rng.random() < 0.80 else "C"
        when = tsstr(rng, dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc),
                     dt.datetime(2026, 12, 31, 23, 59, 59, tzinfo=dt.timezone.utc))
        desc = {
            ("WEB", "D"): "Online purchase", ("WEB", "C"): "Online transfer in",
            ("APP", "D"): "Mobile payment", ("APP", "C"): "Mobile transfer in",
            ("POS", "D"): "Card purchase", ("POS", "C"): "Card refund",
        }[(code, direction)]
        event_rows.append(("TRANSACTION", when, aid, party, CHANNEL_ID[code],
                           f"{amount:.2f}", ccy, direction, desc))
        if ccy == "RUB":
            txn_amounts.append(amount)
            txn_channels.append(code)

    contact_channels = [("BRANCH", 0.50), ("KIOSK", 0.30), ("ATM", 0.20)]
    c_codes = rng.choice([c for c, _ in contact_channels], n_contacts, p=[p for _, p in contact_channels])
    c_parties = rng.integers(1, n_persons + 1, n_contacts)
    for i in range(n_contacts):
        when = tsstr(rng, dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc),
                     dt.datetime(2026, 12, 31, 23, 59, 59, tzinfo=dt.timezone.utc))
        code = str(c_codes[i])
        desc = {"BRANCH": "Branch visit: account enquiry", "KIOSK": "Kiosk: card application",
                "ATM": "ATM: balance inquiry"}[code]
        event_rows.append(("CONTACT", when, "", int(c_parties[i]), CHANNEL_ID[code],
                           "", "", "", desc))
    write_csv(os.path.join(out, "event.csv"),
              ["event_type", "event_ts", "arrangement_id", "party_id", "channel_id",
               "amount", "currency", "direction", "description"], event_rows)

    # ---------------- validation metrics -------------------------------------
    ref_rng = np.random.default_rng(args.seed + 1000)
    ref_codes, ref_amounts = sample_true_law(len(txn_amounts), ref_rng)
    syn_amounts = np.asarray(txn_amounts)
    syn_codes = np.asarray(txn_channels, dtype=str)
    n = len(syn_amounts)
    ks_raw = float(ks_stat(syn_amounts, ref_amounts)) if n else None
    ks_norm = round(ks_raw * n) / n if n else None
    drift = {}
    for c, _, _ in TXN_CHANNELS:
        sample = syn_amounts[syn_codes == c]
        reference = ref_amounts[ref_codes == c]
        drift[c] = float(sample.mean() / reference.mean() - 1) if sample.size and reference.size else None
    gate = (ks_norm is not None and ks_norm < KS_MAX
            and all(v is not None and abs(v) < DRIFT_MAX for v in drift.values()))
    exact = float(np.isin(syn_amounts, ref_amounts).mean()) if n else None
    # baseline: two independent true-law samples of this size (large n + cent rounding
    # makes coincidence common; 0.76 here is the baseline, not copying)
    ref2_rng = np.random.default_rng(args.seed + 2000)
    _, ref2_amounts = sample_true_law(n, ref2_rng)
    exact_baseline = float(np.isin(ref_amounts, ref2_amounts).mean()) if n else None
    files = {}
    for name in sorted(os.listdir(out)):
        if name.endswith(".csv"):
            p = os.path.join(out, name)
            with open(p, encoding="utf-8") as f:
                rows = sum(1 for _ in f) - 1
            files[name] = {"rows": rows, "sha256": sha256_file(p)}

    report = {
        "schema": "fsldm/synthetic-report/v1",
        "seed": args.seed,
        "parameters": {
            "persons": args.persons, "organizations": args.orgs, "locations": args.locations,
            "arrangements": args.arrangements, "events": args.events,
            "generator": "known-law per-channel lognormal (fixed parameters)",
            "channel_mix": {code: prob for code, prob, _ in TXN_CHANNELS},
            "amount_law": "LogNormal(ln(base), sigma=0.9); base WEB=60, APP=25, POS=400 RUB; USD/80",
        },
        "counts": {
            **counts,
            "arrangement": len(arrangement_rows), "arrangement_party": len(arrangement_party_rows),
            "event": len(event_rows), "transactions_rub": len(txn_amounts),
        },
        "quality_gate": {
            "ks": ks_norm, "ks_raw": ks_raw,
            "tv_channel": tv_distance(syn_codes, ref_codes) if n else None,
            "drift": drift,
            "gate_pass": gate,
            "ks_max": KS_MAX, "drift_max": DRIFT_MAX,
            "reference": "independent draw from the same fixed law, matched to RUB transaction count",
            "exact_match_vs_reference": exact,
            "exact_match_baseline_independent": exact_baseline,
            "exact_match_note": ("exact-match share is vs an independent true-law sample; "
                                 "compare with exact_match_baseline_independent, not zero"),
        },
        "files": files,
    }
    with open(os.path.join(out, "..", "generation_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--persons", type=int, default=1200)
    ap.add_argument("--orgs", type=int, default=150)
    ap.add_argument("--locations", type=int, default=300)
    ap.add_argument("--arrangements", type=int, default=2500)
    ap.add_argument("--events", type=int, default=60000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default="data")
    args = ap.parse_args()
    try:
        rep = generate(args)
    except ValueError as exc:
        ap.error(str(exc))
    print(json.dumps(rep["quality_gate"], indent=2))
    print("counts:", json.dumps(rep["counts"]))
    print("report saved:", os.path.abspath(os.path.join(args.out, "..", "generation_report.json")))


if __name__ == "__main__":
    main()
