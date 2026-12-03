"""Chaos generator for Order, Order Item and Payment drops: the simulated upstream's order feed.

Like a real source, it exports one newline-delimited JSON file per entity per business day, on
its own schedule. An Order's status changes arrive as new rows with a newer `updated_at`; its
Order Items and Payments arrive with it on its purchase day. The first export also carries all
history before that day. Duplicates, late rows, malformed rows and orphan Order Items and
Payments are injected at seeded rates, with a separate seed for each day, and the schema changes
on known days. Its state is its own: the last day it exported, and the late rows it still owes.

Usage: python -m source_system.order_drops --run-date 2026-12-03 --out data/landing --state data/source/orders.json
"""

import argparse
import json
import random
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from source_system.customer_drops import (
    DATE_SHIFT,
    FIRST_BUSINESS_DATE,
    LAUNCH_DATE,
    REPEAT_RATE,
    business_date,
    days_to_export,
    download,
    olist_orders,
    read_csv,
    shift_timestamp,
)

ENTITIES = ["orders", "order_items", "payments"]
FAULTS = {
    "orders": ["missing_id", "bad_timestamp"],
    "order_items": ["missing_id", "bad_number"],
    "payments": ["missing_id", "bad_number"],
}
NUMBER_COLUMN = {"order_items": "price", "payments": "payment_value"}
# Known schema changes, for the schema drift ticket to catch.
ORDER_CHANNEL_FROM = date(2017, 2, 1) + DATE_SHIFT  # Orders gain an order_channel column.
PAYMENT_AMOUNT_FROM = date(2017, 3, 1) + DATE_SHIFT  # Payments rename payment_value to payment_amount.
# Late rows arrive 1 to 6 days late: some inside Silver's 3-day lookback, some outside it.
MAX_DELAY_DAYS = 6
MILESTONES = [
    ("created", "order_purchase_timestamp"),
    ("approved", "order_approved_at"),
    ("shipped", "order_delivered_carrier_date"),
    ("delivered", "order_delivered_customer_date"),
]

Row = dict[str, Any]
Feed = dict[str, list[Row]]


@dataclass(frozen=True)
class ChaosRates:
    """Chance, per row per day, of each fault. All zero gives clean feeds."""

    duplicate: float = 0.0
    malformed: float = 0.0
    late: float = 0.0
    orphan: float = 0.0


@dataclass
class OrderSourceState:
    """The upstream's own bookkeeping: the last day it exported, and the late rows it still owes."""

    last_exported: date | None = None
    late: list[Row] = field(default_factory=list)


def empty_feed() -> Feed:
    return {entity: [] for entity in ENTITIES}


def day_of(timestamp: str) -> date:
    return date.fromisoformat(timestamp[:10])


def order_events(order: dict[str, str], customer_unique_id: str) -> list[Row]:
    """One row per status change, each showing only the milestones reached by then.

    Olist's milestone times are sometimes out of order or equal, so each row's `updated_at` is
    moved to 1 second after the previous row's: a later status always has a newer `updated_at`.
    """
    steps: list[tuple[str, str | None]] = [(status, column) for status, column in MILESTONES if order[column]]
    if order["order_status"] != steps[-1][0]:
        steps.append((order["order_status"], None))  # a final status with no milestone of its own
    shown: dict[str, str | None] = {column: None for _, column in MILESTONES}
    events: list[Row] = []
    previous = datetime.fromisoformat(order["order_purchase_timestamp"])
    for status, column in steps:
        if column is None:
            at = previous + timedelta(days=1)
        else:
            shown[column] = order[column]
            at = max(datetime.fromisoformat(order[column]), previous + timedelta(seconds=1) if events else previous)
        previous = at
        events.append(
            {
                "order_id": order["order_id"],
                "customer_unique_id": customer_unique_id,
                "order_status": status,
                **shown,
                "order_estimated_delivery_date": order["order_estimated_delivery_date"],
                "updated_at": at.isoformat(sep=" "),
            }
        )
    return events


def load_events(
    customers_csv: Path,
    orders_csv: Path,
    items_csv: Path,
    payments_csv: Path,
    shift: timedelta = timedelta(0),
    repeat_rate: float = 0.0,
) -> dict[date, Feed]:
    """Every clean row the source will ever export, by the business day it happens."""
    events: dict[date, Feed] = {}
    purchased_at = {}
    for order in olist_orders(customers_csv, orders_csv, shift, repeat_rate):
        purchased_at[order["order_id"]] = order["order_purchase_timestamp"]
        for row in order_events(order, order["customer_unique_id"]):
            events.setdefault(day_of(row["updated_at"]), empty_feed())["orders"].append(row)
    for item in read_csv(items_csv):
        at = purchased_at[item["order_id"]]
        row = {
            "order_id": item["order_id"],
            "order_item_id": int(item["order_item_id"]),
            "product_id": item["product_id"],
            "seller_id": item["seller_id"],
            "shipping_limit_date": shift_timestamp(item["shipping_limit_date"], shift),
            "price": float(item["price"]),
            "freight_value": float(item["freight_value"]),
            "updated_at": at,
        }
        events.setdefault(day_of(at), empty_feed())["order_items"].append(row)
    for payment in read_csv(payments_csv):
        at = purchased_at[payment["order_id"]]
        row = {
            "order_id": payment["order_id"],
            "payment_sequential": int(payment["payment_sequential"]),
            "payment_type": payment["payment_type"],
            "payment_installments": int(payment["payment_installments"]),
            "payment_value": float(payment["payment_value"]),
            "updated_at": at,
        }
        events.setdefault(day_of(at), empty_feed())["payments"].append(row)
    return events


def clean_feed(events: dict[date, Feed], day: date, start: date) -> Feed:
    """The day's clean rows. The first export (day == start) also carries all history before it."""
    feed = empty_feed()
    for event_day in sorted(events):
        if event_day == day or (day == start and event_day < start):
            for entity in ENTITIES:
                feed[entity].extend(events[event_day][entity])
    return feed


def malform(entity: str, row: Row, fault: str) -> Row:
    """A copy of the row with one fault that Silver must quarantine."""
    broken = dict(row)
    if fault == "missing_id":
        broken["order_id"] = ""
    elif fault == "bad_timestamp":
        broken["updated_at"] = "not-a-timestamp"
    else:
        broken[NUMBER_COLUMN[entity]] = "n/a"
    return broken


def shape(entity: str, row: Row, day: date) -> Row:
    """The row as the source's schema on that day writes it."""
    if entity == "orders" and day >= ORDER_CHANNEL_FROM:
        return {**row, "order_channel": "app" if row["order_id"][-1:] in "01234567" else "web"}
    if entity == "payments" and day >= PAYMENT_AMOUNT_FROM:
        return {("payment_amount" if column == "payment_value" else column): v for column, v in row.items()}
    return row


def advance(
    state: OrderSourceState, events: dict[date, Feed], day: date, start: date, rates: ChaosRates, seed: int
) -> tuple[OrderSourceState, Feed]:
    """One business day of the source: today's rows, minus those it delays, plus the late rows now due.

    Each day has its own seed, so a day's export depends only on the state before it and the
    date, never on which run produced it. The state passed in is not changed.
    """
    rng = random.Random(f"{seed}:orders:{day.isoformat()}")  # noqa: S311  # repeatable test data, not security
    clean = clean_feed(events, day, start)
    feed = empty_feed()
    still_late = []
    for late in state.late:
        if date.fromisoformat(late["due"]) <= day:
            feed[late["entity"]].append(late["row"])
        else:
            still_late.append(late)

    for entity in ENTITIES:
        for row in clean[entity]:
            if rng.random() < rates.late:
                due = day + timedelta(days=rng.randint(1, MAX_DELAY_DAYS))
                still_late.append({"due": due.isoformat(), "entity": entity, "row": row})
                continue
            if rng.random() < rates.malformed:
                row = malform(entity, row, rng.choice(FAULTS[entity]))
            feed[entity].append(row)
            if rng.random() < rates.duplicate:
                feed[entity].append(dict(row))
        if entity != "orders":
            for row in clean[entity]:
                if rng.random() < rates.orphan:
                    feed[entity].append({**row, "order_id": f"orphan-{rng.getrandbits(64):016x}"})

    shaped = {entity: [shape(entity, row, day) for row in feed[entity]] for entity in ENTITIES}
    return OrderSourceState(last_exported=day, late=still_late), shaped


def save_state(path: Path, state: OrderSourceState) -> None:
    """Write the state as JSON, beside the target first, so a crash mid-write never corrupts it."""
    data = {"last_exported": state.last_exported.isoformat() if state.last_exported else None, "late": state.late}
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.part")
    # Not sort_keys: a late row must come out with its columns in the order it went in.
    partial.write_text(json.dumps(data), encoding="utf-8")
    partial.replace(path)


def load_state(path: Path) -> OrderSourceState:
    """The state save_state wrote, or a brand-new OrderSourceState() on the very first run."""
    if not path.exists():
        return OrderSourceState()
    data = json.loads(path.read_text(encoding="utf-8"))
    last_exported = date.fromisoformat(data["last_exported"]) if data["last_exported"] else None
    return OrderSourceState(last_exported=last_exported, late=data["late"])


def write_drop(out: Path, day: date, feed: Feed) -> dict[str, Path]:
    """One JSON-lines file per entity, even an empty one, so every exported day is visible."""
    day_str = day.isoformat()
    paths = {}
    for entity in ENTITIES:
        path = out / entity / f"ingest_date={day_str}" / f"{entity}_{day_str}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in feed[entity]), encoding="utf-8")
        paths[entity] = path
    return paths


def log_drop(day: date, feed: Feed) -> None:
    rows = {entity: len(feed[entity]) for entity in ENTITIES}
    print(json.dumps({"event": "order_drop", "ingest_date": day.isoformat(), "rows": rows}))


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
    parser.add_argument("--orphan-rate", type=float, default=0.002)
    args = parser.parse_args(argv)

    end = business_date(args.run_date, args.launch_date, args.start)
    events = load_events(
        download("olist_customers_dataset.csv", args.cache),
        download("olist_orders_dataset.csv", args.cache),
        download("olist_order_items_dataset.csv", args.cache),
        download("olist_order_payments_dataset.csv", args.cache),
        DATE_SHIFT,
        REPEAT_RATE,
    )
    rates = ChaosRates(args.duplicate_rate, args.malformed_rate, args.late_rate, args.orphan_rate)
    state = load_state(args.state)
    for day in days_to_export(state.last_exported, args.start, end):
        state, feed = advance(state, events, day, args.start, rates, args.seed)
        write_drop(args.out, day, feed)
        log_drop(day, feed)
        # After every day, so a crash loses at most that day, and rerunning rewrites the same bytes.
        save_state(args.state, state)
    return 0


if __name__ == "__main__":
    exit_code = main(sys.argv[1:])
    if exit_code != 0:
        sys.exit(exit_code)
