"""The simulated marketplace catalogue: the Product and Seller drop chaos generator."""

import csv
import json
from datetime import date, timedelta

import pytest

from source_system.catalog_drops import (
    COLUMNS,
    ENTITIES,
    ID_COLUMN,
    MAX_DELAY_DAYS,
    CatalogSourceState,
    ChaosRates,
    Corrections,
    advance,
    clean_feed,
    corrections_from,
    load_events,
    load_state,
    main,
    malform,
    save_state,
    write_drop,
)
from source_system.customer_drops import DATE_SHIFT

START = date(2017, 1, 1)
LAUNCH = date(2026, 12, 1)
NO_CHAOS = ChaosRates()

ORDERS_CSV = """order_id,customer_id,order_status,order_purchase_timestamp,order_approved_at,\
order_delivered_carrier_date,order_delivered_customer_date,order_estimated_delivery_date
o1,c1,delivered,2017-01-02 10:00:00,,,,2017-01-20 00:00:00
o2,c2,delivered,2016-12-30 08:00:00,,,,2017-01-15 00:00:00
o3,c3,shipped,2017-01-03 11:00:00,,,,2017-01-25 00:00:00
"""
ITEMS_CSV = """order_id,order_item_id,product_id,seller_id,shipping_limit_date,price,freight_value
o1,1,p1,s1,2017-01-05 10:00:00,58.90,13.29
o2,1,p2,s2,2017-01-03 08:00:00,99.00,20.00
o3,1,p1,s3,2017-01-06 11:00:00,58.90,15.10
"""
PRODUCTS_CSV = """product_id,product_category_name,product_name_lenght,product_description_lenght,\
product_photos_qty,product_weight_g,product_length_cm,product_height_cm,product_width_cm
p1,perfumaria,40,287,1,225,16,10,14
p2,artes,44,276,1,1000,30,18,20
p9,brinquedos,30,100,1,500,10,10,10
"""
SELLERS_CSV = """seller_id,seller_zip_code_prefix,seller_city,seller_state
s1,13023,campinas,SP
s2,01001,sao paulo,SP
s3,40010,salvador,BA
"""
CHAOS = ["--duplicate-rate", "0.3", "--malformed-rate", "0.3", "--late-rate", "0.3", "--correction-rate", "0.3"]


@pytest.fixture
def olist(tmp_path):
    cache = tmp_path / "olist"
    cache.mkdir()
    for name, text in [("orders", ORDERS_CSV), ("order_items", ITEMS_CSV), ("products", PRODUCTS_CSV)]:
        (cache / f"olist_{name}_dataset.csv").write_text(text)
    (cache / "olist_sellers_dataset.csv").write_text(SELLERS_CSV)
    return cache


@pytest.fixture
def events(olist):
    names = ("orders", "order_items", "products", "sellers")
    return load_events(*[olist / f"olist_{name}_dataset.csv" for name in names])


def test_the_catalogue_moves_its_dates_with_the_orders(olist):
    names = ("orders", "order_items", "products", "sellers")
    shifted = load_events(*[olist / f"olist_{name}_dataset.csv" for name in names], shift=DATE_SHIFT)
    assert shifted[date(2026, 11, 30)]["products"][0]["updated_at"] == "2026-11-30 10:00:00"


@pytest.fixture
def choices(events):
    return corrections_from(events)


def ids(rows, entity):
    return sorted(row[ID_COLUMN[entity]] for row in rows)


def run_days(events, choices, days, rates=NO_CHAOS, seed=1):
    state, feeds = CatalogSourceState(), {}
    for offset in range(days):
        day = START + timedelta(days=offset)
        state, feeds[day] = advance(state, events, choices, day, START, rates, seed)
    return state, feeds


def test_a_product_and_seller_appear_on_the_day_of_their_first_sale(events):
    # p1 sells on 01-02 and again on 01-03, so it appears once, on 01-02.
    assert ids(events[date(2017, 1, 2)]["products"], "products") == ["p1"]
    assert date(2017, 1, 3) not in events or events[date(2017, 1, 3)]["products"] == []
    assert events[date(2017, 1, 2)]["products"][0]["updated_at"] == "2017-01-02 10:00:00"
    assert ids(events[date(2017, 1, 3)]["sellers"], "sellers") == ["s3"]


def test_a_product_never_sold_is_never_exported(events):
    assert "p9" not in [row["product_id"] for feed in events.values() for row in feed["products"]]


def test_rows_keep_olists_column_names_typos_included(events):
    (row,) = events[date(2017, 1, 2)]["products"]
    assert list(row) == COLUMNS["products"]
    assert row["product_name_lenght"] == "40"


def test_the_first_export_also_carries_all_history_before_it(events):
    first = clean_feed(events, START, START)
    assert ids(first["products"], "products") == ["p2"]
    assert ids(first["sellers"], "sellers") == ["s2"]
    assert clean_feed(events, date(2017, 1, 2), START)["products"][0]["product_id"] == "p1"


def test_with_no_chaos_every_row_is_exported_exactly_once(events, choices):
    _, feeds = run_days(events, choices, 5)
    for entity in ENTITIES:
        sent = [row for feed in feeds.values() for row in feed[entity]]
        expected = [row for feed in events.values() for row in feed[entity]]
        assert sorted(map(json.dumps, sent)) == sorted(map(json.dumps, expected))


def test_a_correction_is_a_new_row_with_one_attribute_changed_and_a_newer_updated_at(events, choices):
    state, feeds = run_days(events, choices, 5, ChaosRates(correction=1.0))
    corrected = [row for row in feeds[date(2017, 1, 2)]["products"] if row["product_id"] == "p2"]
    assert len(corrected) == 1
    assert corrected[0]["product_category_name"] != "artes"
    assert corrected[0]["updated_at"] == "2017-01-02 00:00:00"
    assert {k: v for k, v in corrected[0].items() if k not in ("product_category_name", "updated_at")} == {
        "product_id": "p2",
        "product_name_lenght": "44",
        "product_description_lenght": "276",
        "product_photos_qty": "1",
        "product_weight_g": "1000",
        "product_length_cm": "30",
        "product_height_cm": "18",
        "product_width_cm": "20",
    }
    assert state.corrected["products"]["p2"]["updated_at"] == "2017-01-05 00:00:00"


def test_a_seller_correction_moves_the_whole_address_to_another_known_one(events, choices):
    _, feeds = run_days(events, choices, 2, ChaosRates(correction=1.0))
    (moved,) = [row for row in feeds[date(2017, 1, 2)]["sellers"] if row["seller_id"] == "s2"]
    address = (moved["seller_zip_code_prefix"], moved["seller_city"], moved["seller_state"])
    assert address in choices.addresses
    assert address != ("01001", "sao paulo", "SP")


def test_only_rows_already_exported_can_be_corrected(events, choices):
    _, feeds = run_days(events, choices, 1, ChaosRates(correction=1.0))
    # Day 1 is the first export: nothing was known before it, so nothing is corrected.
    assert [row["updated_at"] for row in feeds[START]["products"]] == ["2016-12-30 08:00:00"]


def test_a_second_correction_starts_from_the_first(events):
    choices = Corrections(categories=["artes", "bebes", "cama"], addresses=[("1", "a", "SP"), ("2", "b", "SP")])
    state, _ = run_days(events, choices, 3, ChaosRates(correction=1.0))
    # artes -> another, then -> not that one: the 2nd correction never "fixes" back to what it was.
    first = advance(CatalogSourceState(), events, choices, date(2017, 1, 2), START, ChaosRates(correction=1.0), 1)
    assert (
        state.corrected["products"]["p2"]["product_category_name"]
        != (first[0].corrected["products"]["p2"]["product_category_name"])
    )


def test_a_late_row_arrives_within_the_delay_window_unchanged(events, choices):
    state, feeds = run_days(events, choices, 1, ChaosRates(late=1.0))
    assert feeds[START] == {"products": [], "sellers": []}
    due = [date.fromisoformat(late["due"]) for late in state.late]
    assert all(START < day <= START + timedelta(days=MAX_DELAY_DAYS) for day in due)
    _, later = run_days(events, choices, MAX_DELAY_DAYS + 1, ChaosRates(late=1.0))
    arrived = [row for day, feed in later.items() if day > START for row in feed["products"]]
    assert clean_feed(events, START, START)["products"][0] in arrived


@pytest.mark.parametrize(
    ("entity", "fault", "column", "value"),
    [
        ("products", "missing_id", "product_id", ""),
        ("sellers", "missing_id", "seller_id", ""),
        ("products", "bad_number", "product_weight_g", "n/a"),
        ("sellers", "bad_number", "seller_zip_code_prefix", "n/a"),
        ("products", "bad_timestamp", "updated_at", "not-a-timestamp"),
    ],
)
def test_malform_breaks_exactly_one_column(events, entity, fault, column, value):
    row = next(row for feed in events.values() for row in feed[entity])
    broken = malform(entity, row, fault)
    assert broken[column] == value
    assert {k: v for k, v in broken.items() if k != column} == {k: v for k, v in row.items() if k != column}


def test_chaos_duplicates_and_malforms_rows(events, choices):
    _, feeds = run_days(events, choices, 5, ChaosRates(duplicate=1.0, malformed=1.0))
    products = [row for feed in feeds.values() for row in feed["products"]]
    assert len(products) == 4  # 2 Products, each sent twice
    assert all(row != original for row in products for original in [r for f in events.values() for r in f["products"]])


def test_a_day_depends_only_on_the_state_before_it_and_the_date(events, choices):
    rates = ChaosRates(0.3, 0.3, 0.3, 0.3)
    state, feeds = run_days(events, choices, 4, rates)
    resumed = advance(state, events, choices, date(2017, 1, 5), START, rates, 1)
    assert resumed == advance(state, events, choices, date(2017, 1, 5), START, rates, 1)
    assert run_days(events, choices, 4, rates) == (state, feeds)


def test_advance_never_changes_the_state_it_was_given(events, choices):
    state, _ = run_days(events, choices, 3, ChaosRates(late=0.5, correction=1.0))
    before = json.dumps(state.__dict__, sort_keys=True, default=str)
    advance(state, events, choices, date(2017, 1, 4), START, ChaosRates(late=0.5, correction=1.0), 1)
    assert json.dumps(state.__dict__, sort_keys=True, default=str) == before


def test_state_round_trips(tmp_path, events, choices):
    state, _ = run_days(events, choices, 3, ChaosRates(late=0.5, correction=1.0))
    path = tmp_path / "source" / "catalog.json"
    save_state(path, state)
    assert load_state(path) == state
    assert not path.with_name("catalog.json.part").exists()


def test_a_brand_new_source_has_empty_state(tmp_path):
    assert load_state(tmp_path / "missing.json") == CatalogSourceState()


def test_write_drop_writes_a_csv_per_entity_even_when_empty(tmp_path):
    feed = {"products": [], "sellers": [dict.fromkeys(COLUMNS["sellers"], "x")]}
    paths = write_drop(tmp_path, START, feed)
    assert paths["products"] == tmp_path / "products" / "ingest_date=2017-01-01" / "products_2017-01-01.csv"
    assert paths["products"].read_text() == ",".join(COLUMNS["products"]) + "\n"
    assert list(csv.DictReader(paths["sellers"].open())) == feed["sellers"]


def test_main_exports_every_day_up_to_the_business_date_then_nothing_new(tmp_path, olist, capsys):
    argv = ["--out", str(tmp_path / "landing"), "--state", str(tmp_path / "catalog.json"), "--cache", str(olist)]
    run = ["--run-date", (LAUNCH + timedelta(days=3)).isoformat(), "--launch-date", LAUNCH.isoformat(), *argv]
    assert main([*run, *CHAOS]) == 0
    files = sorted(path.name for path in (tmp_path / "landing" / "products").rglob("*.csv"))
    assert files == ["products_2026-11-30.csv"] + [f"products_2026-12-0{day}.csv" for day in range(1, 4)]
    first = capsys.readouterr().out
    assert json.loads(first.splitlines()[0])["event"] == "catalog_drop"
    assert main([*run, *CHAOS]) == 0
    assert capsys.readouterr().out == ""
