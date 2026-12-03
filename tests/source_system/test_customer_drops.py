"""The simulated upstream system: the Customer File Drop chaos generator."""

import json
import urllib.request
from datetime import date, timedelta
from pathlib import Path

import pytest

from source_system.customer_drops import (
    DATE_SHIFT,
    FAULTS,
    FIRST_BUSINESS_DATE,
    LAUNCH_DATE,
    ChaosRates,
    Customer,
    SourceState,
    advance,
    business_date,
    days_to_export,
    download,
    generate,
    load_customers,
    load_state,
    main,
    malform,
    olist_orders,
    save_state,
    shift_timestamp,
    write_drop,
)

DAY_1 = date(2017, 1, 1)
DAY_2 = date(2017, 1, 2)
NO_CHAOS = ChaosRates()

CUSTOMERS_CSV = """customer_id,customer_unique_id,customer_zip_code_prefix,customer_city,customer_state
c1,alice,1001,sao paulo,SP
c2,bob,20040,rio de janeiro,RJ
c3,alice,30110,belo horizonte,MG
c4,carla,40010,salvador,BA
c5,carla,50010,recife,PE
"""
ORDERS_CSV = """"order_id","customer_id","order_status","order_purchase_timestamp"
o1,"c1",delivered,2017-01-01 10:56:33
o2,"c2",delivered,2017-01-02 08:00:00
o3,"c3",delivered,2017-03-01 09:30:00
o4,"c4",delivered,2017-01-01 23:59:59
o5,"c5",delivered,2017-01-01 08:00:00
"""


@pytest.fixture
def olist(tmp_path):
    cache = tmp_path / "olist"
    cache.mkdir()
    (cache / "olist_customers_dataset.csv").write_text(CUSTOMERS_CSV)
    (cache / "olist_orders_dataset.csv").write_text(ORDERS_CSV)
    return cache


@pytest.fixture
def customers(olist):
    return load_customers(olist / "olist_customers_dataset.csv", olist / "olist_orders_dataset.csv")


def ids(rows):
    return [row["customer_unique_id"] for row in rows]


def test_a_customer_is_one_unique_id_at_their_first_order(customers):
    assert [c.unique_id for c in customers] == ["alice", "bob", "carla"]
    alice = customers[0]
    assert (alice.city, alice.updated_at) == ("sao paulo", DAY_1)
    assert customers[2].city == "recife", "on a same-day tie the earlier purchase wins"


def orders_of(olist, repeat_rate=0.0):
    return olist_orders(
        olist / "olist_customers_dataset.csv", olist / "olist_orders_dataset.csv", DATE_SHIFT, repeat_rate
    )


def test_every_date_moves_by_whole_weeks_so_weekdays_stay_true(olist):
    assert DATE_SHIFT.days % 7 == 0
    (o1,) = [order for order in orders_of(olist) if order["order_id"] == "o1"]
    assert o1["order_purchase_timestamp"] == "2026-11-29 10:56:33"
    assert date(2026, 11, 29).weekday() == date(2017, 1, 1).weekday()


def test_a_blank_date_stays_blank():
    assert shift_timestamp("", DATE_SHIFT) == ""


def test_orders_come_in_purchase_order_each_with_its_own_buyer(olist):
    buyers = [(order["order_id"], order["customer_unique_id"]) for order in orders_of(olist)]
    assert buyers == [("o5", "carla"), ("o1", "alice"), ("o4", "carla"), ("o2", "bob"), ("o3", "alice")]


def test_a_repeat_order_goes_to_someone_who_has_already_bought(olist):
    assert {order["customer_unique_id"] for order in orders_of(olist, repeat_rate=1.0)} == {"carla"}


def test_a_customer_keeps_the_address_of_their_own_first_order(olist):
    files = (olist / "olist_customers_dataset.csv", olist / "olist_orders_dataset.csv")
    (carla,) = load_customers(*files, DATE_SHIFT, repeat_rate=1.0)
    assert (carla.unique_id, carla.city, carla.updated_at) == ("carla", "recife", date(2026, 11, 29))


def test_repeats_are_the_same_on_every_run(olist):
    assert orders_of(olist, repeat_rate=0.5) == orders_of(olist, repeat_rate=0.5)


def test_each_run_exports_up_to_yesterday():
    assert business_date(LAUNCH_DATE, LAUNCH_DATE, FIRST_BUSINESS_DATE) == LAUNCH_DATE - timedelta(days=1)


def test_a_customer_appears_from_the_day_of_their_first_order(customers):
    drops = generate(customers, DAY_1, 2, NO_CHAOS, seed=1)
    assert ids(drops[DAY_1]) == ["alice", "carla"]
    assert ids(drops[DAY_2]) == ["alice", "bob", "carla"]


def test_without_chaos_each_row_is_the_clean_customer(customers):
    drops = generate(customers, DAY_1, 1, NO_CHAOS, seed=1)
    assert drops[DAY_1][0] == {
        "customer_unique_id": "alice",
        "zip_code_prefix": "1001",
        "city": "sao paulo",
        "state": "SP",
        "updated_at": "2017-01-01",
    }


def test_duplicates_repeat_a_row(customers):
    drops = generate(customers, DAY_1, 1, ChaosRates(duplicate=1.0), seed=1)
    assert ids(drops[DAY_1]) == ["alice", "alice", "carla", "carla"]
    assert drops[DAY_1][0] == drops[DAY_1][1]


@pytest.mark.parametrize(
    ("fault", "column", "value"),
    [
        ("missing_id", "customer_unique_id", ""),
        ("bad_zip", "zip_code_prefix", "not-a-zip"),
        ("bad_date", "updated_at", "not-a-date"),
    ],
)
def test_each_fault_breaks_one_column(customers, fault, column, value):
    row = generate(customers, DAY_1, 1, NO_CHAOS, seed=1)[DAY_1][0]
    broken = malform(row, fault)
    assert broken[column] == value
    assert {k: v for k, v in broken.items() if k != column} == {k: v for k, v in row.items() if k != column}
    assert row["customer_unique_id"] == "alice", "the original row is not changed"


def test_malformed_rows_replace_the_clean_row(customers):
    drops = generate(customers, DAY_1, 30, ChaosRates(malformed=1.0), seed=1)
    rows = [row for day_rows in drops.values() for row in day_rows]
    clean = generate(customers, DAY_1, 30, NO_CHAOS, seed=1)
    assert len(rows) == sum(len(day_rows) for day_rows in clean.values())
    faults_seen = {fault for fault in FAULTS for row in rows if malform(row, fault) == row}
    assert faults_seen == set(FAULTS)


def test_a_changed_address_appears_the_next_day(customers):
    drops = generate(customers, DAY_1, 2, ChaosRates(address_change=1.0), seed=3)
    day_1 = {row["customer_unique_id"]: row for row in drops[DAY_1]}
    day_2 = {row["customer_unique_id"]: row for row in drops[DAY_2]}
    assert all(row["updated_at"] == "2017-01-01" for row in day_1.values())
    assert day_2["alice"]["updated_at"] == "2017-01-02"
    assert day_2["bob"]["updated_at"] == "2017-01-02", "bob is new today, so he has not moved yet"
    addresses = {(c.zip_code_prefix, c.city, c.state) for c in customers}
    assert all((row["zip_code_prefix"], row["city"], row["state"]) in addresses for row in day_2.values())
    moved = [uid for uid in day_1 if day_2[uid]["city"] != day_1[uid]["city"]]
    assert moved, "at least one existing Customer has a new address"


def test_a_move_keeps_the_new_address_on_later_days(customers):
    drops = generate(customers, DAY_1, 3, ChaosRates(address_change=0.5), seed=7)
    for day, next_day in [(DAY_1, DAY_2), (DAY_2, date(2017, 1, 3))]:
        today = {row["customer_unique_id"]: row for row in drops[day]}
        for row in drops[next_day]:
            if row["updated_at"] != next_day.isoformat():
                assert row == today[row["customer_unique_id"]]


def test_the_same_seed_gives_byte_identical_file_drops(customers, tmp_path):
    rates = ChaosRates(duplicate=0.3, malformed=0.3, address_change=0.3)
    first = [write_drop(tmp_path / "a", d, r) for d, r in generate(customers, DAY_1, 3, rates, seed=9).items()]
    second = [write_drop(tmp_path / "b", d, r) for d, r in generate(customers, DAY_1, 3, rates, seed=9).items()]
    assert [p.read_bytes() for p in first] == [p.read_bytes() for p in second]
    other = generate(customers, DAY_1, 3, rates, seed=10)
    assert other != generate(customers, DAY_1, 3, rates, seed=9)


def test_a_drop_lands_under_its_ingest_date(customers, tmp_path):
    rows = generate(customers, DAY_1, 1, NO_CHAOS, seed=1)[DAY_1]
    path = write_drop(tmp_path, DAY_1, rows)
    assert path == tmp_path / "customers" / "ingest_date=2017-01-01" / "customers_2017-01-01.csv"
    lines = path.read_text().splitlines()
    assert lines[0] == "customer_unique_id,zip_code_prefix,city,state,updated_at"
    assert lines[1] == "alice,1001,sao paulo,SP,2017-01-01"
    assert b"\r\n" not in path.read_bytes()
    assert write_drop(tmp_path, DAY_1, rows[:1]) == path, "a re-run overwrites the day's drop"
    assert len(path.read_text().splitlines()) == 2


def test_download_fetches_once_into_the_cache(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "f.csv").write_text("a,b\n")
    cache = tmp_path / "cache" / "olist"
    path = download("f.csv", cache, base_url=source.as_uri())
    assert path == cache / "f.csv"
    assert path.read_text() == "a,b\n"
    (source / "f.csv").unlink()
    assert download("f.csv", cache, base_url=source.as_uri()) == path


def test_download_uses_the_cache_without_a_network_call(tmp_path):
    (tmp_path / "f.csv").write_text("cached\n")
    assert download("f.csv", tmp_path, base_url="https://example.invalid").read_text() == "cached\n"


def test_an_interrupted_download_is_not_cached(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "f.csv").write_text("a,b\n")
    cache = tmp_path / "cache"

    def interrupted(url, filename):
        Path(filename).write_text("a,")
        raise ConnectionResetError

    monkeypatch.setattr(urllib.request, "urlretrieve", interrupted)
    with pytest.raises(ConnectionResetError):
        download("f.csv", cache, base_url=source.as_uri())
    assert not (cache / "f.csv").exists()
    monkeypatch.undo()
    assert download("f.csv", cache, base_url=source.as_uri()).read_text() == "a,b\n"


def test_two_downloads_at_once_never_share_a_temporary_file(tmp_path, monkeypatch):
    # The Customer and Order feeds run in parallel and share the cache, so both can miss it at once.
    source = tmp_path / "source"
    source.mkdir()
    (source / "f.csv").write_text("a,b\n")
    cache = tmp_path / "cache"
    targets = []
    real_urlretrieve = urllib.request.urlretrieve

    def recording(url, filename):
        targets.append(filename)
        return real_urlretrieve(url, filename)

    monkeypatch.setattr(urllib.request, "urlretrieve", recording)
    download("f.csv", cache, base_url=source.as_uri())
    (cache / "f.csv").unlink()
    download("f.csv", cache, base_url=source.as_uri())
    assert len(set(targets)) == 2
    assert all(Path(target).parent == cache for target in targets)


def test_download_refuses_plain_http(tmp_path):
    with pytest.raises(ValueError, match="refusing"):
        download("f.csv", tmp_path, base_url="http://example.com")


LAUNCH = date(2026, 12, 1)
CHAOS = ["--duplicate-rate", "0.3", "--malformed-rate", "0.3", "--address-change-rate", "0.5"]


def run_source(olist, root, run_date, *extra):
    """One scheduled run of the source system, with its landing zone and state under root."""
    args = ["--run-date", run_date.isoformat(), "--launch-date", LAUNCH.isoformat()]
    args += ["--out", str(root / "landing"), "--state", str(root / "source" / "state.json"), "--cache", str(olist)]
    return main([*args, *extra])


def exported(root):
    return {path.name: path.read_bytes() for path in sorted((root / "landing").rglob("*.csv"))}


def test_the_launch_day_maps_to_the_first_business_day():
    assert business_date(LAUNCH, LAUNCH, DAY_1) == DAY_1


def test_each_real_day_after_launch_is_one_business_day_later():
    assert business_date(LAUNCH + timedelta(days=45), LAUNCH, DAY_1) == DAY_1 + timedelta(days=45)


def test_a_run_before_launch_has_no_business_day():
    with pytest.raises(ValueError, match=r"."):
        business_date(LAUNCH - timedelta(days=1), LAUNCH, DAY_1)


def test_a_new_source_exports_from_the_first_business_day():
    assert days_to_export(None, DAY_1, date(2017, 1, 3)) == [DAY_1, DAY_2, date(2017, 1, 3)]


def test_the_window_starts_the_day_after_the_watermark():
    assert days_to_export(DAY_2, DAY_1, date(2017, 1, 4)) == [date(2017, 1, 3), date(2017, 1, 4)]


@pytest.mark.parametrize("watermark", [date(2017, 1, 4), date(2017, 1, 5)])
def test_a_caught_up_source_has_nothing_to_export(watermark):
    assert days_to_export(watermark, DAY_1, date(2017, 1, 4)) == []


def test_a_source_with_no_state_file_starts_empty(tmp_path):
    assert load_state(tmp_path / "missing" / "state.json") == SourceState()


def test_the_state_survives_a_save_and_load(tmp_path):
    moved = Customer("alice", "20040", "rio de janeiro", "RJ", DAY_2)
    state = SourceState(last_exported=DAY_2, customers={"alice": moved})
    path = tmp_path / "source" / "state.json"
    save_state(path, state)
    assert load_state(path) == state
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]


def test_advance_moves_the_watermark_and_leaves_the_old_state_alone(customers):
    before = SourceState()
    after, rows = advance(before, customers, DAY_1, NO_CHAOS, seed=1)
    assert before == SourceState()
    assert after.last_exported == DAY_1
    assert ids(rows) == ["alice", "carla"]


def test_a_days_export_depends_only_on_the_state_and_the_date(customers):
    rates = ChaosRates(duplicate=0.3, malformed=0.3, address_change=0.5)
    state, _ = advance(SourceState(), customers, DAY_1, rates, seed=1)
    assert advance(state, customers, DAY_2, rates, seed=1) == advance(state, customers, DAY_2, rates, seed=1)


def test_the_launch_run_exports_the_first_business_day_and_logs_it(olist, tmp_path, capsys):
    assert run_source(olist, tmp_path, LAUNCH) == 0
    logs = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(log["event"], log["ingest_date"]) for log in logs] == [("customer_drop", "2026-11-30")]
    assert list(exported(tmp_path)) == ["customers_2026-11-30.csv"]
    assert "2026-11-29" in exported(tmp_path)["customers_2026-11-30.csv"].decode(), "re-dated to the present"


def test_rerunning_the_same_day_exports_nothing(olist, tmp_path, capsys):
    run_source(olist, tmp_path, LAUNCH)
    first = exported(tmp_path)
    assert first
    capsys.readouterr()
    assert run_source(olist, tmp_path, LAUNCH) == 0
    assert capsys.readouterr().out == ""
    assert exported(tmp_path) == first


def test_skipped_days_are_caught_up_by_the_next_run(olist, tmp_path, capsys):
    run_source(olist, tmp_path, LAUNCH)
    capsys.readouterr()
    run_source(olist, tmp_path, LAUNCH + timedelta(days=3))
    logs = [json.loads(line)["ingest_date"] for line in capsys.readouterr().out.splitlines()]
    assert logs == ["2026-12-01", "2026-12-02", "2026-12-03"]


def test_daily_runs_and_one_catch_up_run_export_the_same_bytes(olist, tmp_path):
    for offset in range(4):
        run_source(olist, tmp_path / "daily", LAUNCH + timedelta(days=offset), *CHAOS)
    run_source(olist, tmp_path / "catch_up", LAUNCH + timedelta(days=3), *CHAOS)
    assert len(exported(tmp_path / "daily")) == 4
    assert exported(tmp_path / "daily") == exported(tmp_path / "catch_up")


def test_the_source_never_re_exports_a_day_its_watermark_has_passed(olist, tmp_path):
    run_source(olist, tmp_path, LAUNCH)
    assert exported(tmp_path)
    for path in (tmp_path / "landing").rglob("*.csv"):
        path.unlink()
    run_source(olist, tmp_path, LAUNCH)
    assert exported(tmp_path) == {}


def test_the_source_keeps_its_state_outside_the_landing_zone(olist, tmp_path):
    run_source(olist, tmp_path, LAUNCH)
    assert load_state(tmp_path / "source" / "state.json").last_exported == FIRST_BUSINESS_DATE
    assert [p.name for p in (tmp_path / "landing").iterdir()] == ["customers"]


def test_a_run_before_launch_fails_loudly(olist, tmp_path):
    with pytest.raises(ValueError, match=r"."):
        run_source(olist, tmp_path, LAUNCH - timedelta(days=1))
    assert not (tmp_path / "landing").exists()


@pytest.mark.parametrize("missing", ["--run-date", "--out", "--state"])
def test_main_requires_run_date_out_and_state(olist, tmp_path, missing):
    args = {"--run-date": "2026-12-01", "--out": str(tmp_path), "--state": str(tmp_path / "s.json")}
    args["--cache"] = str(olist)
    del args[missing]
    with pytest.raises(SystemExit):
        main([part for pair in args.items() for part in pair])


def test_main_help_describes_the_generator(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    assert "Chaos generator for Customer File Drops" in capsys.readouterr().out
