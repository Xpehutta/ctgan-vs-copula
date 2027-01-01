"""Generate one seeded calendar year of linked, entirely synthetic payment histories."""
import argparse
import calendar
from collections import defaultdict
import csv
import datetime as dt
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "synthetic"))
import generate_synthetic as core  # noqa: E402

YEAR = 2026
MONTHS = range(1, 13)
# Calendar weights apply to discretionary purchases, never payroll or account balances.
SEASON = np.array([.88, .85, .96, .98, 1, .99, .95, 1, 1.07, 1.08, 1.17, 1.42])
CODES, MIX, BASES = zip(*core.TXN_CHANNELS)


def stamp(month, day, hour, minute=0, second=0):
    return dt.datetime(YEAR, month, day, hour, minute, second, tzinfo=dt.timezone.utc).isoformat()


def money(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def generate(out, customers=1000, events=60000, seed=42):
    """IDs in the generated files follow the identity order used by the CSV loader."""
    if customers < 2 or seed < 0:
        raise ValueError("Use at least two customers and a nonnegative seed")
    employers = max(1, customers // 20)
    scheduled = 36 * customers + 12 * employers + 2 * (events // 50) + events // 25
    if events <= scheduled:
        raise ValueError(f"Need more than {scheduled} events to include purchases after scheduled payments")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    dims = SimpleNamespace(out=out, persons=customers, orgs=employers, locations=customers)
    counts = core.write_dimensions(dims, rng)
    people = range(1, customers + 1)
    firms = range(customers + 1, customers + employers + 1)
    # A stable employer, spending propensity and digital preference connect the months.
    jobs = rng.permutation(np.arange(customers) % employers + customers + 1)
    pay = np.clip(rng.lognormal(np.log(70000), .43, customers), 30000, 300000)
    pay = np.rint(pay / 100).astype(int) * 10000  # integer kopecks
    burden = rng.uniform(.62, .94, customers)
    preferred = rng.choice(3, size=customers, p=MIX)
    activity = rng.lognormal(0, .63, customers) * (pay / 7000000) ** .25
    profiles = [(i, f"C{i:07d}", jobs[i-1], i, core.CHANNEL_ID[CODES[preferred[i-1]]],
                 money(pay[i-1])) for i in people]
    core.write_csv(out / "customer.csv",
                   ["party_id", "customer_no", "employer_id", "primary_account_id",
                    "preferred_channel_id", "monthly_salary"], profiles)

    accounts, roles, reserves = [], [], []
    secondary = {}

    def add_account(owner, product, status, reserve=None, joint=None, guarantor=None):
        aid = len(accounts) + 1
        currency = core.PRODUCTS[product - 1][3]
        opened = core.daterange(rng, dt.date(2023, 1, 1), dt.date(2025, 12, 31))
        closed = dt.date(2026, 6, 30) if status == "CLOSED" else None
        accounts.append((f"40817{aid:015d}", product, currency, status, opened, closed))
        roles.append((aid, owner, "OWNER", 60 if joint else 100, opened, closed))
        if joint:
            roles.append((aid, joint, "OWNER", 40, opened, closed))
        if guarantor:
            roles.append((aid, guarantor, "GUARANTOR", None, opened, closed))
        if reserve is not None:
            reserves.append((aid, reserve))
        return aid

    # Primary RUB account IDs match the respective person or employer ID.
    for i in people:
        add_account(i, 1, "OPEN", int(pay[i-1] * rng.uniform(.6, 2.2)))
    base_payroll = np.zeros(employers, dtype=np.int64)
    np.add.at(base_payroll, jobs - customers - 1, pay)
    for i, payroll in zip(firms, base_payroll):
        add_account(i, 1, "OPEN", int(payroll))
    for i in people:
        product = int(rng.choice([2, 3, 4, 5, 6, 7, 8], p=[.12, .32, .12, .12, .07, .17, .08]))
        status = str(rng.choice(["OPEN", "BLOCKED", "CLOSED", "PENDING"], p=[.81, .06, .09, .04]))
        other = (i - 1 + int(rng.integers(1, customers))) % customers + 1
        joint = other if product in (1, 2, 7) and rng.random() < .25 else None
        guarantor = other if product in (5, 6) and rng.random() < .3 else None
        # Only funded, open current accounts and debit cards participate in payments.
        funded = status == "OPEN" and product in (2, 3)
        opening = int(rng.integers(30000, 100000)) * (1 if product == 2 else 100) if funded else None
        aid = add_account(i, product, status, opening, joint, guarantor)
        if funded:
            secondary[i] = (aid, core.PRODUCTS[product - 1][3])
    core.write_csv(out / "arrangement.csv",
                   ["arrangement_no", "product_id", "currency", "status", "opened_on", "closed_on"], accounts)
    core.write_csv(out / "arrangement_party.csv",
                   ["arrangement_id", "party_id", "party_role", "share_pct", "valid_from", "valid_to"], roles)
    counts.update(arrangement=len(accounts), arrangement_party=len(roles), customer=customers,
                  opening=len(reserves))

    # File order assigns the event IDs referenced by each transfer. Timestamps define
    # business order. Amounts stay in integer minor units until CSV serialization.
    postings = defaultdict(list)
    rows = transfers = 0
    with (out / "event.csv").open("w", newline="") as ef, (out / "transfer.csv").open("w", newline="") as tf:
        writer, pairs = csv.writer(ef), csv.writer(tf)
        writer.writerow(["event_type", "event_ts", "arrangement_id", "party_id", "channel_id",
                         "amount", "currency", "direction", "description"])
        pairs.writerow(["debit_event_id", "credit_event_id", "kind"])

        def post(ts, owner, direction, cents, kind, channel="WEB", aid=None, currency="RUB"):
            nonlocal rows
            rows += 1
            postings[aid or owner].append((ts, cents if direction == "C" else -cents))
            writer.writerow(("TRANSACTION", ts, aid or owner, owner, core.CHANNEL_ID[channel],
                             money(cents), currency, direction, kind))

        def transfer(ts, sender, recipient, cents, kind, channel):
            nonlocal transfers
            post(ts, sender, "D", cents, kind, channel)
            post(ts, recipient, "C", cents, kind, channel)
            pairs.writerow((rows - 1, rows, kind))
            transfers += 1

        # Separate random stream so changing income assumptions leaves purchases intact.
        flows = np.random.default_rng([seed, YEAR])
        paydays = flows.integers(3, 8, employers)
        raises = flows.uniform(.00, .095, employers)
        bonuses = flows.uniform(.05, .32, employers)
        employer_index = jobs - customers - 1
        for month in MONTHS:
            # Employer-wide shifts plus individual monthly variation in hours worked.
            factor = flows.uniform(.98, 1.02, employers)
            if month >= 7:
                factor += raises
            if month == 12:
                factor += bonuses
            salaries = np.rint(pay * factor[employer_index] * flows.uniform(.95, 1.05, customers)).astype(int)
            payrolls = np.zeros(employers, dtype=np.int64)
            np.add.at(payrolls, employer_index, salaries)
            dates = []
            for firm, payday, payroll in zip(firms, paydays, payrolls):
                day = dt.date(YEAR, month, int(payday))
                while day.weekday() > 4:
                    day += dt.timedelta(days=1)
                dates.append(day.day)
                post(stamp(month, 1, 7), firm, "C", int(payroll * rng.uniform(1.01, 1.08)), "RECEIPTS")
            for i in people:
                day = dates[employer_index[i-1]]
                transfer(stamp(month, day, 9, i % 60, i // 60 % 60),
                         int(jobs[i-1]), i, int(salaries[i-1]), "PAYROLL", "WEB")
                # One aggregate bill covers recurring living costs. Some months also
                # include an irregular large expense, especially during the holidays.
                winter = 1.06 if month in (1, 2, 11, 12) else 1.0
                extra = flows.uniform(.18, .48) if flows.random() < (.24 if month == 12 else .09) else 0
                share = burden[i-1] * winter * rng.uniform(.88, 1.12) + extra
                costs = int(pay[i-1] * min(share, 1.32))
                post(stamp(month, 10 + i % 7, 11, i % 60), i, "D", costs, "HOUSEHOLD", "APP")

        def random_time(month):
            day = int(rng.integers(1, calendar.monthrange(YEAR, month)[1] + 1))
            hour = int(rng.triangular(5, 18, 24))
            return stamp(month, day, hour, int(rng.integers(60)), int(rng.integers(60)))

        for _ in range(events // 50):
            sender = int(rng.integers(1, customers + 1))
            recipient = (sender - 1 + int(rng.integers(1, customers))) % customers + 1
            cents = int(np.clip(rng.lognormal(np.log(1000), .7), 100, 5000)) * 100
            transfer(random_time(int(rng.integers(1, 13))), sender, recipient, cents, "P2P", "APP")

        for _ in range(events // 25):
            rows += 1
            writer.writerow(("CONTACT", random_time(int(rng.integers(1, 13))), None,
                             int(rng.integers(1, customers + 1)), int(rng.integers(4, 7)),
                             None, None, None, "ENQUIRY"))

        n = events - rows
        buyers = rng.choice(customers, n, p=activity / activity.sum())
        months = rng.choice(list(MONTHS), n, p=SEASON / SEASON.sum())
        channels = np.where(rng.random(n) < .55, preferred[buyers], rng.choice(3, n, p=MIX))
        # The benchmark's lognormal law applies to purchases only. Scale by income.
        scale = np.asarray(BASES)[channels] * (pay[buyers] / 7000000) ** .35
        amounts = rng.lognormal(np.log(scale), core.SIGMA)
        for buyer, month, channel, amount in zip(buyers, months, channels, amounts):
            i = int(buyer) + 1
            aid, ccy = secondary[i] if i in secondary and rng.random() < .4 else (i, "RUB")
            cents = max(1, round(float(amount) * 100 * (core.USD_SCALE if ccy == "USD" else 1)))
            post(random_time(int(month)), i, "D", cents, "PURCHASE", CODES[channel], aid, ccy)
    # Unusual seeds can put large bills or payments before the next salary.
    # Increase only insufficient starting reserves. Never insert balancing events.
    opening = []
    for aid, initial in reserves:
        balance = int(initial)
        shortfall = 0
        for _, change in sorted(postings[aid], key=lambda item: item[0]):
            balance += change
            shortfall = max(shortfall, -balance)
        opening.append((aid, money(initial + shortfall)))
    core.write_csv(out / "opening.csv", ["arrangement_id", "opening_balance"], opening)
    counts.update(event=rows, transfer=transfers)
    manifest = {"year": YEAR, "seed": seed, "numpy": np.__version__, "counts": counts,
                "sha256": {name: core.sha256_file(out / (name + ".csv")) for name in counts}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(".local/data"))
    parser.add_argument("--customers", type=int, default=1000)
    parser.add_argument("--events", type=int, default=60000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    print(generate(args.out, args.customers, args.events, args.seed)["counts"])
