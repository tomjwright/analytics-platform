"""Chaos generator for Customer File Drops: a simulated upstream system.

Like a real source, it keeps its own state (every Customer it knows, and the last day it
exported) and exports one full CSV snapshot per business day, on its own schedule. A
Customer appears from the day of their first Olist Order. Duplicates, malformed rows and
address changes are injected at seeded rates, with a separate seed for each day.

Usage: python -m source_system.customer_drops --run-date 2026-12-03 --out data/landing --state data/source/state.json
"""

import argparse
import csv
import json
import random
import sys
import urllib.request
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path

# Pinned to a commit, so the source data can never change under a seed.
OLIST_COMMIT = "d9e49802f3e92d09ee94ab9ccc5e457f207a8959"
OLIST_URL = f"https://raw.githubusercontent.com/olist/work-at-olist-data/{OLIST_COMMIT}/datasets"
COLUMNS = ["customer_unique_id", "zip_code_prefix", "city", "state", "updated_at"]
FAULTS = ["missing_id", "bad_zip", "bad_date"]
# The real day the source went live, and the Olist day it exported first.
LAUNCH_DATE = date(2026, 12, 1)
FIRST_BUSINESS_DATE = date(2017, 1, 1)


@dataclass(frozen=True)
class ChaosRates:
    """Chance, per row per day, of each fault. All zero gives clean snapshots."""

    duplicate: float = 0.0
    malformed: float = 0.0
    address_change: float = 0.0


@dataclass(frozen=True)
class Customer:
    unique_id: str
    zip_code_prefix: str
    city: str
    state: str
    updated_at: date


def download(name: str, cache_dir: Path, base_url: str = OLIST_URL) -> Path:
    """Download one Olist file into cache_dir, unless it is already there."""
    url = f"{base_url}/{name}"
    if not url.startswith(("https://", "file://")):
        raise ValueError(f"refusing to download from {url}")
    path = cache_dir / name
    if not path.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        # Download beside the target, then rename: an interrupted download never looks cached.
        partial = path.with_name(f"{name}.part")
        urllib.request.urlretrieve(url, partial)  # noqa: S310  # nosemgrep: dynamic-urllib-use-detected
        partial.replace(path)
    return path


def read_csv(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))


def load_customers(customers_csv: Path, orders_csv: Path) -> list[Customer]:
    """One Customer per customer_unique_id, as at the day of their first Order."""
    order_day: dict[str, date] = {}
    for row in read_csv(orders_csv):
        order_day[row["customer_id"]] = date.fromisoformat(row["order_purchase_timestamp"][:10])

    first: dict[str, Customer] = {}
    for row in read_csv(customers_csv):
        customer = Customer(
            unique_id=row["customer_unique_id"],
            zip_code_prefix=row["customer_zip_code_prefix"],
            city=row["customer_city"],
            state=row["customer_state"],
            updated_at=order_day[row["customer_id"]],
        )
        earlier = first.get(customer.unique_id)
        if earlier is None or customer.updated_at < earlier.updated_at:
            first[customer.unique_id] = customer
    return sorted(first.values(), key=lambda c: c.unique_id)


def to_row(customer: Customer) -> dict[str, str]:
    return {
        "customer_unique_id": customer.unique_id,
        "zip_code_prefix": customer.zip_code_prefix,
        "city": customer.city,
        "state": customer.state,
        "updated_at": customer.updated_at.isoformat(),
    }


def malform(row: dict[str, str], fault: str) -> dict[str, str]:
    """A copy of the row with one fault that Silver must quarantine."""
    broken = dict(row)
    if fault == "missing_id":
        broken["customer_unique_id"] = ""
    elif fault == "bad_zip":
        broken["zip_code_prefix"] = "not-a-zip"
    else:
        broken["updated_at"] = "not-a-date"
    return broken


@dataclass
class SourceState:
    """The upstream system's database: every Customer it knows, and the last day it exported."""

    last_exported: date | None = None
    customers: dict[str, Customer] = field(default_factory=dict)


def advance(
    state: SourceState, customers: list[Customer], day: date, rates: ChaosRates, seed: int
) -> tuple[SourceState, list[dict[str, str]]]:
    """One business day of the source: Customers move, new Customers arrive, then it exports a snapshot.

    Each day has its own seed, so a day's export depends only on the state before it and the
    date, never on which run produced it. The state passed in is not changed.
    """
    rng = random.Random(f"{seed}:{day.isoformat()}")  # noqa: S311  # repeatable test data, not security
    current = dict(state.customers)

    # Existing Customers move before today's new Customers arrive.
    for unique_id in sorted(current):
        if rng.random() < rates.address_change:
            new_address = rng.choice(customers)
            current[unique_id] = replace(
                current[unique_id],
                zip_code_prefix=new_address.zip_code_prefix,
                city=new_address.city,
                state=new_address.state,
                updated_at=day,
            )
    for customer in customers:
        if customer.updated_at <= day and customer.unique_id not in current:
            current[customer.unique_id] = customer

    rows = []
    for unique_id in sorted(current):
        row = to_row(current[unique_id])
        if rng.random() < rates.malformed:
            row = malform(row, rng.choice(FAULTS))
        rows.append(row)
        if rng.random() < rates.duplicate:
            rows.append(dict(row))
    return SourceState(last_exported=day, customers=current), rows


def generate(
    customers: list[Customer], start: date, days: int, rates: ChaosRates, seed: int
) -> dict[date, list[dict[str, str]]]:
    """The exports of a brand-new source over its first days, from start. For tests and one-off loads."""
    state = SourceState()
    drops: dict[date, list[dict[str, str]]] = {}
    for offset in range(days):
        day = start + timedelta(days=offset)
        state, drops[day] = advance(state, customers, day, rates, seed)
    return drops


def business_date(run_date: date, launch_date: date, start: date) -> date:
    """The Olist day a run exports up to: launch_date is start, and each real day after it is one Olist day later.

    TODO(ticket 42):
    - Keep it pure: no date.today(). The job passes the run date in, so any day can be rerun.
    - A run before launch_date has no business date. Raise ValueError rather than return a day before start.
    """
    if run_date < launch_date:
        raise ValueError("Run date is before launch date")
    return start + (run_date - launch_date)


def days_to_export(last_exported: date | None, start: date, end: date) -> list[date]:
    """The source's watermark window: every day after last_exported, up to end, inclusive and in order.

    TODO(ticket 42):
    - Nothing exported yet (None): the window starts at start.
    - Already exported up to end or later: nothing to do, so [].
    - timedelta(days=1) steps one day; `range` only works on integers.
    """
    if last_exported is None:
        int_dates = (end - start).days + 1
        return [start + timedelta(days=i) for i in range(int_dates)]
    if last_exported >= end:
        return []
    int_dates = (end - last_exported).days
    return [last_exported + timedelta(days=i) for i in range(1,int_dates+1)]


def save_state(path: Path, state: SourceState) -> None:
    """Write the state as JSON, so the next run carries on where this one stopped.

    TODO(ticket 42):
    - JSON has no date type: store dates as ISO strings (date.isoformat()).
    - dataclasses.asdict(customer) turns a Customer into a dict.
    - Create the parent folder if it is missing.
    - Write beside the target, then rename, as `download` does: a crash mid-write must never
      leave a half-written state file for the next run to read.
    """
    


def load_state(path: Path) -> SourceState:
    """The state save_state wrote, or a brand-new SourceState() if there is no file yet (the first run).

    TODO(ticket 42): the reverse of save_state. date.fromisoformat turns the strings back into dates.
    """
    raise NotImplementedError


def write_drop(out: Path, day: date, rows: list[dict[str, str]]) -> Path:
    day_str = day.isoformat()
    path = out / "customers" / f"ingest_date={day_str}" / f"customers_{day_str}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def log_drop(day: date, rows: list[dict[str, str]], path: Path) -> None:
    print(json.dumps({"event": "customer_drop", "ingest_date": day.isoformat(), "rows": len(rows), "path": str(path)}))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-date", type=date.fromisoformat, required=True)
    parser.add_argument("--launch-date", type=date.fromisoformat, default=LAUNCH_DATE)
    parser.add_argument("--start", type=date.fromisoformat, default=FIRST_BUSINESS_DATE)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("data/olist"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--duplicate-rate", type=float, default=0.01)
    parser.add_argument("--malformed-rate", type=float, default=0.005)
    parser.add_argument("--address-change-rate", type=float, default=0.001)
    args = parser.parse_args(argv)  # noqa: F841  # TODO(ticket 42): drop this noqa once main uses args

    # TODO(ticket 42): export every day in the source's window, then remember how far it got.
    # - Load the Olist Customers as before:
    #     customers = load_customers(download("olist_customers_dataset.csv", args.cache),
    #                                download("olist_orders_dataset.csv", args.cache))
    #     rates = ChaosRates(args.duplicate_rate, args.malformed_rate, args.address_change_rate)
    # - Work out the business date, and load the state from args.state.
    # - For each day in days_to_export(...): advance the state, write_drop the rows, log_drop it,
    #   then save_state. Saving after every day means a crash loses at most one day.
    # - What happens if the run crashes after write_drop but before save_state? Why is that harmless?
    return 0


if __name__ == "__main__":
    exit_code = main(sys.argv[1:])
    if exit_code != 0:
        sys.exit(exit_code)
