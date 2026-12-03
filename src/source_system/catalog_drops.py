"""Chaos generator for Product and Seller drops: the simulated marketplace catalogue.

Like a real catalogue, it exports one CSV per entity per business day, holding the rows that
changed that day. A Product or Seller appears on the day of its first sale, and the first export
also carries all history before that day. Duplicates, malformed rows and late rows are injected
at seeded rates, with a separate seed for each day. Corrections (a Product's category fixed, a
Seller's address fixed) arrive as a new row with a newer `updated_at`, so Silver keeps the newest
and the Gold dimensions overwrite in place (Type 1). Its state is its own: the last day it
exported, the late rows it still owes, and the corrections it has made.

Usage: python -m source_system.catalog_drops --run-date 2026-12-03 --out data/landing --state data/source/catalog.json
"""

import argparse
import csv
import json
import random
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from operator import itemgetter
from pathlib import Path
from typing import Any

from source_system.customer_drops import (
    DATE_SHIFT,
    FIRST_BUSINESS_DATE,
    LAUNCH_DATE,
    business_date,
    days_to_export,
    download,
    read_csv,
    shift_timestamp,
)

ENTITIES = ["products", "sellers"]
ID_COLUMN = {"products": "product_id", "sellers": "seller_id"}
# The columns as Olist's catalogue names them, typos included: renaming is Silver's job.
COLUMNS = {
    "products": [
        "product_id",
        "product_category_name",
        "product_name_lenght",
        "product_description_lenght",
        "product_photos_qty",
        "product_weight_g",
        "product_length_cm",
        "product_height_cm",
        "product_width_cm",
        "updated_at",
    ],
    "sellers": ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state", "updated_at"],
}
FAULTS = ["missing_id", "bad_number", "bad_timestamp"]
NUMBER_COLUMN = {"products": "product_weight_g", "sellers": "seller_zip_code_prefix"}
ADDRESS_COLUMNS = ["seller_zip_code_prefix", "seller_city", "seller_state"]
# Late rows arrive 1 to 6 days late, so an Order Item can arrive before its Product.
MAX_DELAY_DAYS = 6

Row = dict[str, str]
Feed = dict[str, list[Row]]


@dataclass(frozen=True)
class ChaosRates:
    """Chance, per row per day, of each fault. All zero gives clean feeds."""

    duplicate: float = 0.0
    malformed: float = 0.0
    late: float = 0.0
    correction: float = 0.0


@dataclass(frozen=True)
class Corrections:
    """What a correction can change a row to: any category, or any Seller's address, seen in Olist."""

    categories: list[str]
    addresses: list[tuple[str, str, str]]


@dataclass
class CatalogSourceState:
    """The upstream's own bookkeeping: the last day it exported, the late rows it owes, its corrections."""

    last_exported: date | None = None
    late: list[dict[str, Any]] = field(default_factory=list)
    corrected: dict[str, dict[str, Row]] = field(default_factory=lambda: {entity: {} for entity in ENTITIES})


def empty_feed() -> Feed:
    return {entity: [] for entity in ENTITIES}


def load_events(
    orders_csv: Path, items_csv: Path, products_csv: Path, sellers_csv: Path, shift: timedelta = timedelta(0)
) -> dict[date, Feed]:
    """Every Product and Seller the catalogue will ever export, on the day of its first sale, dates moved by shift."""
    purchased_at = {
        row["order_id"]: shift_timestamp(row["order_purchase_timestamp"], shift) for row in read_csv(orders_csv)
    }
    first_sale: dict[str, dict[str, str]] = {entity: {} for entity in ENTITIES}
    for item in read_csv(items_csv):
        at = purchased_at[item["order_id"]]
        for entity in ENTITIES:
            key = item[ID_COLUMN[entity]]
            if key not in first_sale[entity] or at < first_sale[entity][key]:
                first_sale[entity][key] = at

    events: dict[date, Feed] = {}
    for entity, path in [("products", products_csv), ("sellers", sellers_csv)]:
        for source_row in read_csv(path):
            sold_at = first_sale[entity].get(source_row[ID_COLUMN[entity]])
            if sold_at is None:
                continue  # never sold, so the catalogue never mentions it
            row = {column: source_row[column] for column in COLUMNS[entity] if column != "updated_at"}
            events.setdefault(date.fromisoformat(sold_at[:10]), empty_feed())[entity].append(
                {**row, "updated_at": sold_at}
            )
    for feed in events.values():
        for entity in ENTITIES:
            feed[entity].sort(key=itemgetter(ID_COLUMN[entity]))
    return events


def corrections_from(events: dict[date, Feed]) -> Corrections:
    categories = {row["product_category_name"] for feed in events.values() for row in feed["products"]}
    addresses = {
        (row["seller_zip_code_prefix"], row["seller_city"], row["seller_state"])
        for feed in events.values()
        for row in feed["sellers"]
    }
    return Corrections(sorted(category for category in categories if category), sorted(addresses))


def clean_feed(events: dict[date, Feed], day: date, start: date) -> Feed:
    """The day's new rows. The first export (day == start) also carries all history before it."""
    feed = empty_feed()
    for event_day in sorted(events):
        if event_day == day or (day == start and event_day < start):
            for entity in ENTITIES:
                feed[entity].extend(events[event_day][entity])
    return feed


def known_before(events: dict[date, Feed], day: date, start: date) -> Feed:
    """Every row the catalogue exported on an earlier day, as first sent. Nothing before the first export."""
    feed = empty_feed()
    for event_day in sorted(events):
        if start < day and event_day < day:
            for entity in ENTITIES:
                feed[entity].extend(events[event_day][entity])
    return feed


def correct(entity: str, row: Row, choices: Corrections, rng: random.Random, day: date) -> Row:
    """A new version of the row with one attribute fixed, dated at the start of day."""
    corrected = {**row, "updated_at": f"{day.isoformat()} 00:00:00"}
    if entity == "products":
        others = [category for category in choices.categories if category != row["product_category_name"]]
        corrected["product_category_name"] = rng.choice(others)
    else:
        current = tuple(row[column] for column in ADDRESS_COLUMNS)
        others_address = [address for address in choices.addresses if address != current]
        corrected.update(zip(ADDRESS_COLUMNS, rng.choice(others_address), strict=True))
    return corrected


def malform(entity: str, row: Row, fault: str) -> Row:
    """A copy of the row with one fault that Silver must quarantine."""
    broken = dict(row)
    if fault == "missing_id":
        broken[ID_COLUMN[entity]] = ""
    elif fault == "bad_timestamp":
        broken["updated_at"] = "not-a-timestamp"
    else:
        broken[NUMBER_COLUMN[entity]] = "n/a"
    return broken


def advance(
    state: CatalogSourceState,
    events: dict[date, Feed],
    choices: Corrections,
    day: date,
    start: date,
    rates: ChaosRates,
    seed: int,
) -> tuple[CatalogSourceState, Feed]:
    """One business day of the catalogue: corrections to known rows, today's new rows, and late rows now due.

    Each day has its own seed, so a day's export depends only on the state before it and the
    date, never on which run produced it. The state passed in is not changed.
    """
    rng = random.Random(f"{seed}:catalog:{day.isoformat()}")  # noqa: S311  # repeatable test data, not security
    corrected = {entity: dict(rows) for entity, rows in state.corrected.items()}
    today = clean_feed(events, day, start)
    known = known_before(events, day, start)
    for entity in ENTITIES:
        for row in known[entity]:
            if rng.random() < rates.correction:
                key = row[ID_COLUMN[entity]]
                corrected[entity][key] = correct(entity, corrected[entity].get(key, row), choices, rng, day)
                today[entity].append(corrected[entity][key])

    feed = empty_feed()
    still_late = []
    for late in state.late:
        if date.fromisoformat(late["due"]) <= day:
            feed[late["entity"]].append(late["row"])
        else:
            still_late.append(late)
    for entity in ENTITIES:
        for row in today[entity]:
            if rng.random() < rates.late:
                due = day + timedelta(days=rng.randint(1, MAX_DELAY_DAYS))
                still_late.append({"due": due.isoformat(), "entity": entity, "row": row})
                continue
            if rng.random() < rates.malformed:
                row = malform(entity, row, rng.choice(FAULTS))
            feed[entity].append(row)
            if rng.random() < rates.duplicate:
                feed[entity].append(dict(row))
    return CatalogSourceState(last_exported=day, late=still_late, corrected=corrected), feed


def save_state(path: Path, state: CatalogSourceState) -> None:
    """Write the state as JSON, beside the target first, so a crash mid-write never corrupts it."""
    data = {
        "last_exported": state.last_exported.isoformat() if state.last_exported else None,
        "late": state.late,
        "corrected": state.corrected,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.part")
    partial.write_text(json.dumps(data), encoding="utf-8")
    partial.replace(path)


def load_state(path: Path) -> CatalogSourceState:
    """The state save_state wrote, or a brand-new CatalogSourceState() on the very first run."""
    if not path.exists():
        return CatalogSourceState()
    data = json.loads(path.read_text(encoding="utf-8"))
    last_exported = date.fromisoformat(data["last_exported"]) if data["last_exported"] else None
    return CatalogSourceState(last_exported=last_exported, late=data["late"], corrected=data["corrected"])


def write_drop(out: Path, day: date, feed: Feed) -> dict[str, Path]:
    """One CSV per entity, even an empty one with just its header, so every exported day is visible."""
    day_str = day.isoformat()
    paths = {}
    for entity in ENTITIES:
        path = out / entity / f"ingest_date={day_str}" / f"{entity}_{day_str}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS[entity], lineterminator="\n")
            writer.writeheader()
            writer.writerows(feed[entity])
        paths[entity] = path
    return paths


def log_drop(day: date, feed: Feed) -> None:
    rows = {entity: len(feed[entity]) for entity in ENTITIES}
    print(json.dumps({"event": "catalog_drop", "ingest_date": day.isoformat(), "rows": rows}))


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
    parser.add_argument("--late-rate", type=float, default=0.02)
    parser.add_argument("--correction-rate", type=float, default=0.0005)
    args = parser.parse_args(argv)

    end = business_date(args.run_date, args.launch_date, args.start)
    events = load_events(
        download("olist_orders_dataset.csv", args.cache),
        download("olist_order_items_dataset.csv", args.cache),
        download("olist_products_dataset.csv", args.cache),
        download("olist_sellers_dataset.csv", args.cache),
        DATE_SHIFT,
    )
    choices = corrections_from(events)
    rates = ChaosRates(args.duplicate_rate, args.malformed_rate, args.late_rate, args.correction_rate)
    state = load_state(args.state)
    for day in days_to_export(state.last_exported, args.start, end):
        state, feed = advance(state, events, choices, day, args.start, rates, args.seed)
        write_drop(args.out, day, feed)
        log_drop(day, feed)
        # After every day, so a crash loses at most that day, and rerunning rewrites the same bytes.
        save_state(args.state, state)
    return 0


if __name__ == "__main__":
    exit_code = main(sys.argv[1:])
    if exit_code != 0:
        sys.exit(exit_code)
