"""Chaos generator for Customer File Drops: a simulated upstream system.

Like a real source, it keeps its own state (every Customer it knows, and the last day it
exported) and exports one full CSV snapshot per business day, on its own schedule. A
Customer appears from the day of their first Order. Olist's dates are moved forward to the
present, and some Orders go to Customers who have already bought, so Customers come back.
Duplicates, malformed rows and address changes are injected at seeded rates, with a separate
seed for each day.

Usage: python -m source_system.customer_drops --run-date 2026-12-03 --out data/landing --state data/source/state.json
"""

import argparse
import csv
import json
import random
import sys
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from operator import itemgetter
from pathlib import Path

# Pinned to a commit, so the source data can never change under a seed.
OLIST_COMMIT = "d9e49802f3e92d09ee94ab9ccc5e457f207a8959"
OLIST_URL = f"https://raw.githubusercontent.com/olist/work-at-olist-data/{OLIST_COMMIT}/datasets"
COLUMNS = ["customer_unique_id", "zip_code_prefix", "city", "state", "updated_at"]
FAULTS = ["missing_id", "bad_zip", "bad_date"]
# Olist runs from 2016-09 to 2018-10. Every date moves 517 weeks forward, so the replay reaches
# the present and every date keeps its weekday.
DATE_SHIFT = timedelta(weeks=517)
# The chance that an Order goes to a Customer who has already bought: about 1 Customer in 4 comes back.
REPEAT_RATE = 0.3
# The real day the source went live, and the day it exported first: each run exports up to yesterday.
LAUNCH_DATE = date(2026, 12, 1)
FIRST_BUSINESS_DATE = LAUNCH_DATE - timedelta(days=1)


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
        # Each download gets its own temporary name, so feeds downloading at once never collide.
        partial = path.with_name(f"{name}.{uuid.uuid4().hex}.part")
        urllib.request.urlretrieve(url, partial)  # noqa: S310  # nosemgrep: dynamic-urllib-use-detected
        partial.replace(path)
    return path


def read_csv(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))


def shift_timestamp(value: str, shift: timedelta) -> str:
    """An Olist date or timestamp moved by shift, in the same format. Blank stays blank."""
    if not value:
        return value
    return (datetime.fromisoformat(value) + shift).isoformat(sep=" ")


def olist_orders(
    customers_csv: Path, orders_csv: Path, shift: timedelta = timedelta(0), repeat_rate: float = 0.0
) -> list[dict[str, str]]:
    """Olist's Orders in purchase order, with every date moved by shift and the buyer's customer_unique_id.

    With repeat_rate, that share of Orders goes to someone who has already bought instead, picked
    from all earlier Orders: the more someone has bought, the likelier they buy again. A buyer's
    first Order is always one of their own, so customer_id still points at their own address.
    """
    unique_id = {row["customer_id"]: row["customer_unique_id"] for row in read_csv(customers_csv)}
    # A fixed seed, not the chaos seed: every feed must agree on who bought what.
    rng = random.Random("repeat-customers")  # noqa: S311  # repeatable test data, not security
    buyers: list[str] = []
    orders = []
    for order in sorted(read_csv(orders_csv), key=itemgetter("order_purchase_timestamp", "order_id")):
        buyer = unique_id[order["customer_id"]]
        if buyers and rng.random() < repeat_rate:
            buyer = rng.choice(buyers)
        buyers.append(buyer)
        shifted = {}
        for column, value in order.items():
            if column.endswith(("_timestamp", "_at", "_date")):
                value = shift_timestamp(value, shift)
            shifted[column] = value
        orders.append({**shifted, "customer_unique_id": buyer})
    return orders


def load_customers(
    customers_csv: Path, orders_csv: Path, shift: timedelta = timedelta(0), repeat_rate: float = 0.0
) -> list[Customer]:
    """One Customer per buyer, at the address and on the day of their first Order."""
    address = {row["customer_id"]: row for row in read_csv(customers_csv)}
    first: dict[str, Customer] = {}
    for order in olist_orders(customers_csv, orders_csv, shift, repeat_rate):
        buyer = order["customer_unique_id"]
        if buyer in first:
            continue
        row = address[order["customer_id"]]
        first[buyer] = Customer(
            unique_id=buyer,
            zip_code_prefix=row["customer_zip_code_prefix"],
            city=row["customer_city"],
            state=row["customer_state"],
            updated_at=date.fromisoformat(order["order_purchase_timestamp"][:10]),
        )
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
    """The last day a run exports: start on launch_date, and 1 day later for each real day after it."""
    if run_date < launch_date:
        raise ValueError("Run date is before launch date")
    return start + (run_date - launch_date)


def days_to_export(last_exported: date | None, start: date, end: date) -> list[date]:
    """The source's watermark window: every day after last_exported, up to end, inclusive and in order."""
    if last_exported is None:
        int_dates = (end - start).days + 1
        return [start + timedelta(days=i) for i in range(int_dates)]
    if last_exported >= end:
        return []
    int_dates = (end - last_exported).days
    return [last_exported + timedelta(days=i) for i in range(1, int_dates + 1)]


def save_state(path: Path, state: SourceState) -> None:
    """Write the state as JSON, beside the target first, so a crash mid-write never corrupts it."""
    data = {
        "last_exported": state.last_exported.isoformat() if state.last_exported else None,
        "customers": {
            unique_id: {**asdict(customer), "updated_at": customer.updated_at.isoformat()}
            for unique_id, customer in state.customers.items()
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.part")
    partial.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    partial.replace(path)


def load_state(path: Path) -> SourceState:
    """The state save_state wrote, or a brand-new SourceState() on the very first run."""
    if not path.exists():
        return SourceState()
    data = json.loads(path.read_text(encoding="utf-8"))
    customers = {
        unique_id: Customer(**{**fields, "updated_at": date.fromisoformat(fields["updated_at"])})
        for unique_id, fields in data["customers"].items()
    }
    last_exported = date.fromisoformat(data["last_exported"]) if data["last_exported"] else None
    return SourceState(last_exported=last_exported, customers=customers)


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
    args = parser.parse_args(argv)

    end = business_date(args.run_date, args.launch_date, args.start)
    customers = load_customers(
        download("olist_customers_dataset.csv", args.cache),
        download("olist_orders_dataset.csv", args.cache),
        DATE_SHIFT,
        REPEAT_RATE,
    )
    rates = ChaosRates(args.duplicate_rate, args.malformed_rate, args.address_change_rate)
    state = load_state(args.state)
    for day in days_to_export(state.last_exported, args.start, end):
        state, rows = advance(state, customers, day, rates, args.seed)
        log_drop(day, rows, write_drop(args.out, day, rows))
        # After every day, so a crash loses at most that day, and rerunning rewrites the same bytes.
        save_state(args.state, state)
    return 0


if __name__ == "__main__":
    exit_code = main(sys.argv[1:])
    if exit_code != 0:
        sys.exit(exit_code)
