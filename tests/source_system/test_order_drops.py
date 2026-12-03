"""The simulated upstream system: the Order, Order Item and Payment drop chaos generator."""

import json
from datetime import date, timedelta

import pytest

from source_system.customer_drops import DATE_SHIFT, load_customers
from source_system.order_drops import (
    ENTITIES,
    FAULTS,
    MAX_DELAY_DAYS,
    NUMBER_COLUMN,
    ORDER_CHANNEL_FROM,
    PAYMENT_AMOUNT_FROM,
    ChaosRates,
    OrderSourceState,
    advance,
    clean_feed,
    load_events,
    load_state,
    main,
    malform,
    order_events,
    save_state,
    write_drop,
)

START = date(2017, 1, 1)
LAUNCH = date(2026, 12, 1)
NO_CHAOS = ChaosRates()

CUSTOMERS_CSV = """customer_id,customer_unique_id,customer_zip_code_prefix,customer_city,customer_state
c1,alice,1001,sao paulo,SP
c2,bob,20040,rio de janeiro,RJ
c3,carla,40010,salvador,BA
"""
ORDERS_CSV = """order_id,customer_id,order_status,order_purchase_timestamp,order_approved_at,\
order_delivered_carrier_date,order_delivered_customer_date,order_estimated_delivery_date
o1,c1,delivered,2017-01-01 10:00:00,2017-01-01 10:30:00,2017-01-03 09:00:00,2017-01-06 12:00:00,2017-01-20 00:00:00
o2,c2,canceled,2016-12-30 08:00:00,2016-12-30 09:00:00,,,2017-01-15 00:00:00
o3,c3,shipped,2017-01-02 11:00:00,2017-01-02 11:15:00,2017-01-04 16:00:00,,2017-01-25 00:00:00
"""
ITEMS_CSV = """order_id,order_item_id,product_id,seller_id,shipping_limit_date,price,freight_value
o1,1,p1,s1,2017-01-05 10:00:00,58.90,13.29
o1,2,p2,s1,2017-01-05 10:00:00,10.00,5.00
o2,1,p3,s2,2017-01-03 08:00:00,99.00,20.00
o3,1,p1,s3,2017-01-06 11:00:00,58.90,15.10
"""
PAYMENTS_CSV = """order_id,payment_sequential,payment_type,payment_installments,payment_value
o1,1,credit_card,2,87.19
o2,1,boleto,1,119.00
o3,1,voucher,1,74.00
"""
CHAOS = ["--duplicate-rate", "0.3", "--malformed-rate", "0.3", "--late-rate", "0.3", "--orphan-rate", "0.3"]


@pytest.fixture
def olist(tmp_path):
    cache = tmp_path / "olist"
    cache.mkdir()
    for name, text in [
        ("customers", CUSTOMERS_CSV),
        ("orders", ORDERS_CSV),
        ("order_items", ITEMS_CSV),
        ("order_payments", PAYMENTS_CSV),
    ]:
        (cache / f"olist_{name}_dataset.csv").write_text(text)
    return cache


@pytest.fixture
def events(olist):
    files = [olist / f"olist_{name}_dataset.csv" for name in ("customers", "orders", "order_items", "order_payments")]
    return load_events(*files)


def test_every_feed_agrees_on_the_re_dated_orders_and_their_buyers(olist):
    files = [olist / f"olist_{name}_dataset.csv" for name in ("customers", "orders", "order_items", "order_payments")]
    events = load_events(*files, DATE_SHIFT, repeat_rate=1.0)
    (bob,) = load_customers(files[0], files[1], DATE_SHIFT, repeat_rate=1.0)
    assert {row["customer_unique_id"] for row in all_orders(events)} == {bob.unique_id}
    items = [row for feed in events.values() for row in feed["order_items"]]
    (o2_item,) = [row for row in items if row["order_id"] == "o2"]
    assert (o2_item["updated_at"], o2_item["shipping_limit_date"]) == ("2026-11-27 08:00:00", "2026-12-01 08:00:00")


def all_orders(events):
    return [row for feed in events.values() for row in feed["orders"]]


def statuses(rows, order_id):
    return [(row["order_status"], row["updated_at"][:10]) for row in rows if row["order_id"] == order_id]


def test_each_status_change_is_a_new_row_on_the_day_it_happens(events):
    assert statuses(all_orders(events), "o1") == [
        ("created", "2017-01-01"),
        ("approved", "2017-01-01"),
        ("shipped", "2017-01-03"),
        ("delivered", "2017-01-06"),
    ]


def test_a_status_row_never_shows_a_milestone_from_its_future(events):
    approved = next(r for r in all_orders(events) if r["order_id"] == "o1" and r["order_status"] == "approved")
    assert approved["order_approved_at"] == "2017-01-01 10:30:00"
    assert approved["order_delivered_carrier_date"] is None
    assert approved["order_delivered_customer_date"] is None


def test_a_final_status_with_no_milestone_arrives_the_day_after_the_last_one(events):
    assert statuses(all_orders(events), "o2")[-1] == ("canceled", "2016-12-31")


def olist_order(**milestones):
    columns = {
        "order_id": "o9",
        "customer_id": "c1",
        "order_status": "delivered",
        "order_purchase_timestamp": "2017-01-01 10:00:00",
        "order_approved_at": "",
        "order_delivered_carrier_date": "",
        "order_delivered_customer_date": "",
        "order_estimated_delivery_date": "2017-01-20 00:00:00",
    }
    return {**columns, **milestones}


def test_out_of_order_milestones_still_end_on_the_final_status():
    # Olist has Orders delivered "before" they shipped. Silver keeps the newest updated_at,
    # so the newest row must carry the final status.
    order = olist_order(
        order_approved_at="2017-01-01 10:30:00",
        order_delivered_carrier_date="2017-01-05 09:00:00",
        order_delivered_customer_date="2017-01-04 12:00:00",
    )
    rows = order_events(order, "alice")
    assert max(rows, key=lambda row: row["updated_at"])["order_status"] == "delivered"
    assert rows[-1]["order_delivered_customer_date"] == "2017-01-04 12:00:00"


def test_milestones_at_the_same_moment_get_strictly_newer_rows():
    order = olist_order(order_status="approved", order_approved_at="2017-01-01 10:00:00")
    assert [row["updated_at"] for row in order_events(order, "alice")] == [
        "2017-01-01 10:00:00",
        "2017-01-01 10:00:01",
    ]


def test_a_status_row_shows_the_milestones_reached_so_far_even_when_out_of_order():
    order = olist_order(
        order_approved_at="2017-01-01 10:30:00",
        order_delivered_carrier_date="2017-01-05 09:00:00",
        order_delivered_customer_date="2017-01-04 12:00:00",
    )
    shipped = next(row for row in order_events(order, "alice") if row["order_status"] == "shipped")
    assert shipped["order_delivered_carrier_date"] == "2017-01-05 09:00:00"
    assert shipped["order_delivered_customer_date"] is None


def test_orders_carry_the_customer_unique_id(events):
    assert {r["customer_unique_id"] for r in all_orders(events) if r["order_id"] == "o1"} == {"alice"}


def test_items_and_payments_arrive_on_the_purchase_day(events):
    day_2 = events[date(2017, 1, 2)]
    assert [(r["order_id"], r["order_item_id"]) for r in day_2["order_items"]] == [("o3", 1)]
    assert [r["order_id"] for r in day_2["payments"]] == ["o3"]
    assert day_2["payments"][0]["payment_value"] == 74.0


def test_the_first_export_carries_all_history_before_it(events):
    day_1 = clean_feed(events, START, START)
    assert "o2" in {r["order_id"] for r in day_1["orders"]}
    assert "o2" not in {r["order_id"] for r in clean_feed(events, date(2017, 1, 2), START)["orders"]}


def test_without_chaos_every_item_and_payment_references_an_order_already_sent(events):
    sent: set[str] = set()
    state = OrderSourceState()
    for offset in range(7):
        state, feed = advance(state, events, START + timedelta(days=offset), START, NO_CHAOS, seed=1)
        sent |= {r["order_id"] for r in feed["orders"]}
        assert {r["order_id"] for r in feed["order_items"] + feed["payments"]} <= sent


def test_duplicates_repeat_a_row(events):
    _, feed = advance(OrderSourceState(), events, START, START, ChaosRates(duplicate=1.0), seed=1)
    _, clean = advance(OrderSourceState(), events, START, START, NO_CHAOS, seed=1)
    for entity in ENTITIES:
        assert feed[entity] == [row for row in clean[entity] for _ in range(2)]


@pytest.mark.parametrize(
    ("entity", "fault", "column", "value"),
    [
        ("orders", "missing_id", "order_id", ""),
        ("orders", "bad_timestamp", "updated_at", "not-a-timestamp"),
        ("order_items", "missing_id", "order_id", ""),
        ("order_items", "bad_number", "price", "n/a"),
        ("payments", "missing_id", "order_id", ""),
        ("payments", "bad_number", "payment_value", "n/a"),
    ],
)
def test_each_fault_breaks_one_column(events, entity, fault, column, value):
    assert fault in FAULTS[entity]
    row = clean_feed(events, START, START)[entity][0]
    broken = malform(entity, row, fault)
    assert broken[column] == value
    assert {k: v for k, v in broken.items() if k != column} == {k: v for k, v in row.items() if k != column}


def test_every_entity_with_a_number_has_a_number_fault():
    assert set(NUMBER_COLUMN) == {entity for entity in ENTITIES if "bad_number" in FAULTS[entity]}


def test_a_late_row_is_owed_then_sent_once_on_its_due_day_unchanged(events):
    state, feed = advance(OrderSourceState(), events, START, START, ChaosRates(late=1.0), seed=1)
    assert all(rows == [] for rows in feed.values())
    clean = clean_feed(events, START, START)
    assert len(state.late) == sum(len(rows) for rows in clean.values())

    arrived = []
    for offset in range(1, MAX_DELAY_DAYS + 1):
        day = START + timedelta(days=offset)
        due = [late["row"] for late in state.late if late["due"] == day.isoformat()]
        state, feed = advance(state, {}, day, START, NO_CHAOS, seed=1)
        arrived += feed["orders"] + feed["order_items"] + feed["payments"]
        assert sorted(map(json.dumps, due)) == sorted(
            map(json.dumps, feed["orders"] + feed["order_items"] + feed["payments"])
        )
    assert state.late == []
    assert sorted(map(json.dumps, arrived)) == sorted(json.dumps(r) for rows in clean.values() for r in rows)


def test_late_rows_land_both_inside_and_outside_a_3_day_lookback():
    rows = [{"order_id": f"o{i}", "updated_at": "2017-01-01 00:00:00"} for i in range(200)]
    events = {START: {"orders": rows, "order_items": [], "payments": []}}
    state, _ = advance(OrderSourceState(), events, START, START, ChaosRates(late=1.0), seed=1)
    delays = {(date.fromisoformat(late["due"]) - START).days for late in state.late}
    assert delays == set(range(1, MAX_DELAY_DAYS + 1))


def test_orphans_reference_no_order(events):
    _, feed = advance(OrderSourceState(), events, START, START, ChaosRates(orphan=1.0), seed=1)
    order_ids = {r["order_id"] for r in all_orders(events)}
    for entity in ("order_items", "payments"):
        orphans = [r for r in feed[entity] if r["order_id"] not in order_ids]
        assert len(orphans) == len(clean_feed(events, START, START)[entity])
        assert all(r["order_id"].startswith("orphan-") for r in orphans)
    assert {r["order_id"] for r in feed["orders"]} <= order_ids


def test_orders_gain_a_channel_column_on_a_known_day():
    row = {"order_id": "o1", "updated_at": "x"}
    events = {day: {"orders": [row], "order_items": [], "payments": []} for day in (START, ORDER_CHANNEL_FROM)}
    _, before = advance(OrderSourceState(), events, ORDER_CHANNEL_FROM - timedelta(days=1), START, NO_CHAOS, seed=1)
    _, after = advance(OrderSourceState(), events, ORDER_CHANNEL_FROM, START, NO_CHAOS, seed=1)
    assert before["orders"] == []
    assert after["orders"][0]["order_channel"] in {"app", "web"}


def test_payments_rename_payment_value_on_a_known_day():
    row = {"order_id": "o1", "payment_value": 10.0, "updated_at": "x"}
    events = {day: {"orders": [], "order_items": [], "payments": [row]} for day in (START, PAYMENT_AMOUNT_FROM)}
    _, before = advance(OrderSourceState(), events, START, START, NO_CHAOS, seed=1)
    _, after = advance(OrderSourceState(), events, PAYMENT_AMOUNT_FROM, START, NO_CHAOS, seed=1)
    assert before["payments"] == [row]
    assert after["payments"] == [{"order_id": "o1", "payment_amount": 10.0, "updated_at": "x"}]


def test_the_state_survives_a_save_and_load(tmp_path, events):
    state, _ = advance(OrderSourceState(), events, START, START, ChaosRates(late=0.5), seed=1)
    assert state.late
    save_state(tmp_path / "orders.json", state)
    assert load_state(tmp_path / "orders.json") == state
    assert not (tmp_path / "orders.json.part").exists()


def test_a_source_with_no_state_file_starts_empty(tmp_path):
    assert load_state(tmp_path / "missing.json") == OrderSourceState()


def test_each_entity_lands_as_json_lines_under_its_ingest_date(tmp_path, events):
    _, feed = advance(OrderSourceState(), events, START, START, NO_CHAOS, seed=1)
    paths = write_drop(tmp_path, START, feed)
    for entity in ENTITIES:
        assert paths[entity] == tmp_path / entity / "ingest_date=2017-01-01" / f"{entity}_2017-01-01.jsonl"
        lines = paths[entity].read_text().splitlines()
        assert [json.loads(line) for line in lines] == feed[entity]


def test_a_day_with_no_rows_still_lands_an_empty_file(tmp_path):
    paths = write_drop(tmp_path, START, {entity: [] for entity in ENTITIES})
    assert all(path.read_text() == "" for path in paths.values())


def run_source(olist, out, run_date, *extra):
    argv = ["--run-date", run_date.isoformat(), "--out", str(out / "landing"), "--state", str(out / "orders.json")]
    return main([*argv, "--cache", str(olist), *extra])


def exported(out):
    return {
        path.relative_to(out / "landing").as_posix(): path.read_bytes() for path in (out / "landing").rglob("*.jsonl")
    }


def test_the_launch_run_exports_the_first_business_day_and_logs_it(olist, tmp_path, capsys):
    assert run_source(olist, tmp_path, LAUNCH) == 0
    (log,) = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert log["event"] == "order_drop"
    assert log["ingest_date"] == "2026-11-30"
    assert set(log["rows"]) == set(ENTITIES)
    assert len(exported(tmp_path)) == 3


def test_rerunning_the_same_day_exports_nothing(olist, tmp_path, capsys):
    run_source(olist, tmp_path, LAUNCH)
    first = exported(tmp_path)
    capsys.readouterr()
    assert run_source(olist, tmp_path, LAUNCH) == 0
    assert capsys.readouterr().out == ""
    assert exported(tmp_path) == first


def test_daily_runs_and_one_catch_up_run_export_the_same_bytes(olist, tmp_path):
    for offset in range(8):
        run_source(olist, tmp_path / "daily", LAUNCH + timedelta(days=offset), *CHAOS)
    run_source(olist, tmp_path / "catch_up", LAUNCH + timedelta(days=7), *CHAOS)
    assert exported(tmp_path / "daily") == exported(tmp_path / "catch_up")
    assert len(exported(tmp_path / "daily")) == 8 * 3


def test_the_same_seed_gives_byte_identical_drops(olist, tmp_path):
    run_source(olist, tmp_path / "a", LAUNCH + timedelta(days=5), *CHAOS)
    run_source(olist, tmp_path / "b", LAUNCH + timedelta(days=5), *CHAOS)
    assert exported(tmp_path / "a") == exported(tmp_path / "b")


def test_a_different_seed_gives_different_chaos(olist, tmp_path):
    run_source(olist, tmp_path / "a", LAUNCH + timedelta(days=5), *CHAOS)
    run_source(olist, tmp_path / "b", LAUNCH + timedelta(days=5), *CHAOS, "--seed", "7")
    assert exported(tmp_path / "a") != exported(tmp_path / "b")


def test_a_run_before_launch_fails_loudly(olist, tmp_path):
    with pytest.raises(ValueError, match="before launch"):
        run_source(olist, tmp_path, LAUNCH - timedelta(days=1))
