"""Seam 1: a File Drop in, a Bronze Delta table out, on a local Spark session.

Spark needs Java 17+, so the Spark tests skip when `java` isn't on the PATH. Run them in
WSL (or CI), where it is. The first run downloads the Delta jars, so allow a minute.
"""

import json
import uuid
from datetime import date
from pathlib import Path

import pytest

from analytics_platform.ingestion import bronze
from analytics_platform.ingestion.bronze import (
    FEEDS,
    METADATA_COLUMNS,
    BronzePaths,
    bronze_paths,
    copy_bookmarks,
    ingest,
)
from source_system.catalog_drops import COLUMNS as CATALOG_COLUMNS
from source_system.catalog_drops import ENTITIES as CATALOG_ENTITIES
from source_system.catalog_drops import ID_COLUMN as CATALOG_ID
from source_system.catalog_drops import write_drop as write_catalog_drop
from source_system.customer_drops import write_drop

DAY_1 = date(2017, 1, 1)
DAY_2 = date(2017, 1, 2)
ROW = {"customer_unique_id": "u1", "zip_code_prefix": "1001", "city": "sao paulo", "state": "SP"}
DROP_1 = [
    {**ROW, "updated_at": "2017-01-01"},
    {**ROW, "updated_at": "2017-01-01"},  # a duplicate
    {**ROW, "customer_unique_id": "", "updated_at": "2017-01-01"},  # malformed
]
DROP_2 = [{**ROW, "city": "campinas", "updated_at": "2017-01-02"}]


CUSTOMERS = FEEDS["customers"]


def local_paths(tmp_path, feed):
    return BronzePaths(
        source=str(tmp_path / "landing" / feed),
        table=f"bronze_{feed}_{uuid.uuid4().hex[:8]}",
        checkpoint=str(tmp_path / "_checkpoints" / feed),
        schema_location=str(tmp_path / "_schemas" / feed),
    )


@pytest.fixture
def paths(tmp_path):
    return local_paths(tmp_path, "customers")


def drop(paths, day, rows):
    write_drop(Path(paths.source).parent, day, rows)


def test_bronze_keeps_every_row_including_duplicates_and_malformed(spark, paths):
    drop(paths, DAY_1, DROP_1)
    ingest(spark, CUSTOMERS, paths, auto_loader=False)
    assert spark.table(paths.table).count() == 3


def test_rows_carry_file_name_ingest_timestamp_and_file_drop_date(spark, paths):
    drop(paths, DAY_1, DROP_1)
    ingest(spark, CUSTOMERS, paths, auto_loader=False)
    row = spark.table(paths.table).first()
    assert set(METADATA_COLUMNS) <= set(spark.table(paths.table).columns)
    assert row["_source_file"].endswith("ingest_date=2017-01-01/customers_2017-01-01.csv")
    assert row["_ingested_at"] is not None
    assert row["_file_drop_date"] == DAY_1


def test_rerunning_on_the_same_file_drop_adds_no_rows(spark, paths):
    drop(paths, DAY_1, DROP_1)
    ingest(spark, CUSTOMERS, paths, auto_loader=False)
    ingest(spark, CUSTOMERS, paths, auto_loader=False)
    assert spark.table(paths.table).count() == 3


def test_a_new_file_drop_adds_only_its_own_rows(spark, paths):
    drop(paths, DAY_1, DROP_1)
    ingest(spark, CUSTOMERS, paths, auto_loader=False)
    drop(paths, DAY_2, DROP_2)
    ingest(spark, CUSTOMERS, paths, auto_loader=False)
    days = spark.table(paths.table).groupBy("_file_drop_date").count().collect()
    assert {row["_file_drop_date"]: row["count"] for row in days} == {DAY_1: 3, DAY_2: 1}


def test_bronze_is_partitioned_by_file_drop_date(spark, paths):
    drop(paths, DAY_1, DROP_1)
    ingest(spark, CUSTOMERS, paths, auto_loader=False)
    detail = spark.sql(f"DESCRIBE DETAIL {paths.table}").first()
    assert detail["partitionColumns"] == ["_file_drop_date"]


def test_bronze_paths_read_the_landing_volume_and_write_the_bronze_schema():
    paths = bronze_paths("dev", "dbt_tom_landing", "dbt_tom_bronze", "dbt_tom_ops", "customers")
    assert paths.source == "/Volumes/dev/dbt_tom_landing/files/customers"
    assert paths.table == "dev.dbt_tom_bronze.customers"


def test_the_pipelines_bookmarks_live_in_its_own_checkpoints_volume():
    paths = bronze_paths("dev", "dbt_tom_landing", "dbt_tom_bronze", "dbt_tom_ops", "customers")
    assert paths.checkpoint == "/Volumes/dev/dbt_tom_ops/checkpoints/bronze_customers/checkpoint"
    assert paths.schema_location == "/Volumes/dev/dbt_tom_ops/checkpoints/bronze_customers/schema"


@pytest.mark.parametrize("catalog", ["dev", "staging", "prod"])
def test_nothing_the_pipeline_writes_is_in_the_sources_landing_volume(catalog):
    # The landing volume belongs to the source team, who may clean it up or give us read-only access.
    paths = bronze_paths(catalog, "landing", "bronze", "ops", "customers")
    for path in (paths.checkpoint, paths.schema_location):
        assert path.startswith(f"/Volumes/{catalog}/ops/")
        assert "/landing/" not in path


# One row of each JSON feed, as the source writes it (src/source_system/order_drops.py).
JSON_ROWS = {
    "orders": {
        "order_id": "o1",
        "customer_unique_id": "u1",
        "order_status": "approved",
        "order_purchase_timestamp": "2017-01-01 10:00:00",
        "order_approved_at": "2017-01-01 10:30:00",
        "order_delivered_carrier_date": None,
        "order_delivered_customer_date": None,
        "order_estimated_delivery_date": "2017-01-20 00:00:00",
        "updated_at": "2017-01-01 10:30:00",
    },
    "order_items": {
        "order_id": "o1",
        "order_item_id": 1,
        "product_id": "p1",
        "seller_id": "s1",
        "shipping_limit_date": "2017-01-05 10:00:00",
        "price": 58.9,
        "freight_value": 13.29,
        "updated_at": "2017-01-01 10:00:00",
    },
    "payments": {
        "order_id": "o1",
        "payment_sequential": 1,
        "payment_type": "credit_card",
        "payment_installments": 2,
        "payment_value": 87.19,
        "updated_at": "2017-01-01 10:00:00",
    },
}
JSON_FEEDS = sorted(JSON_ROWS)


def drop_json(paths, feed, day, rows):
    folder = Path(paths.source) / f"ingest_date={day.isoformat()}"
    folder.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row) + "\n" for row in rows)
    (folder / f"{feed}_{day.isoformat()}.jsonl").write_text(text)


def test_every_feed_the_source_sends_has_a_bronze_feed():
    assert sorted(FEEDS) == ["customers", "order_items", "orders", "payments", "products", "sellers"]
    assert {name: feed.file_format for name, feed in FEEDS.items()} == {
        "customers": "csv",
        "orders": "json",
        "order_items": "json",
        "payments": "json",
        "products": "csv",
        "sellers": "csv",
    }


def test_the_catalog_feeds_promise_exactly_the_columns_the_catalogue_sends():
    for entity in CATALOG_ENTITIES:
        assert FEEDS[entity].schema.names == CATALOG_COLUMNS[entity]


@pytest.mark.parametrize("feed", CATALOG_ENTITIES)
def test_a_catalog_feed_keeps_every_row_as_text_including_duplicates_and_malformed(spark, tmp_path, feed):
    paths = local_paths(tmp_path, feed)
    row = dict.fromkeys(CATALOG_COLUMNS[feed], "1")
    rows = [row, row, {**row, CATALOG_ID[feed]: ""}]
    write_catalog_drop(Path(paths.source).parent, DAY_1, {"products": [], "sellers": [], feed: rows})
    ingest(spark, FEEDS[feed], paths, auto_loader=False)
    table = spark.table(paths.table)
    assert table.count() == 3
    assert all(kind == "string" for name, kind in table.dtypes if name in row)
    assert table.first()["_source_file"].endswith(f"ingest_date=2017-01-01/{feed}_2017-01-01.csv")


@pytest.mark.parametrize("feed", JSON_FEEDS)
def test_a_json_feed_keeps_every_row_including_duplicates_and_malformed(spark, tmp_path, feed):
    paths = local_paths(tmp_path, feed)
    row = JSON_ROWS[feed]
    drop_json(paths, feed, DAY_1, [row, row, {**row, "order_id": ""}])
    ingest(spark, FEEDS[feed], paths, auto_loader=False)
    assert spark.table(paths.table).count() == 3


@pytest.mark.parametrize("feed", JSON_FEEDS)
def test_a_json_feed_lands_every_column_as_text_with_ingest_metadata(spark, tmp_path, feed):
    paths = local_paths(tmp_path, feed)
    drop_json(paths, feed, DAY_1, [JSON_ROWS[feed]])
    ingest(spark, FEEDS[feed], paths, auto_loader=False)
    table = spark.table(paths.table)
    assert {name for name, kind in table.dtypes if name in JSON_ROWS[feed]} == set(JSON_ROWS[feed])
    assert all(kind == "string" for name, kind in table.dtypes if name in JSON_ROWS[feed])
    row = table.first()
    assert row["_source_file"].endswith(f"ingest_date=2017-01-01/{feed}_2017-01-01.jsonl")
    assert row["_file_drop_date"] == DAY_1


def test_json_numbers_land_exactly_as_sent(spark, tmp_path):
    # "58.9" stays "58.9": no float rounding, and a bad value like "n/a" is kept for Silver to judge.
    paths = local_paths(tmp_path, "order_items")
    drop_json(paths, "order_items", DAY_1, [JSON_ROWS["order_items"], {**JSON_ROWS["order_items"], "price": "n/a"}])
    ingest(spark, FEEDS["order_items"], paths, auto_loader=False)
    assert sorted(row["price"] for row in spark.table(paths.table).collect()) == ["58.9", "n/a"]


@pytest.mark.parametrize("feed", ["customers", *CATALOG_ENTITIES, *JSON_FEEDS])
def test_a_feed_with_no_files_yet_still_gets_an_empty_bronze_table(spark, tmp_path, feed):
    # A new feed is deployed before the source sends anything (#47). dbt still needs the table.
    paths = local_paths(tmp_path, feed)
    ingest(spark, FEEDS[feed], paths, auto_loader=False)
    table = spark.table(paths.table)
    assert table.count() == 0
    expected = [*FEEDS[feed].schema.names, "_rescued_data", *METADATA_COLUMNS]
    assert sorted(table.columns) == sorted(expected)
    assert spark.sql(f"DESCRIBE DETAIL {paths.table}").first()["partitionColumns"] == ["_file_drop_date"]


def test_files_arriving_after_the_empty_table_are_loaded_into_it(spark, tmp_path):
    paths = local_paths(tmp_path, "orders")
    ingest(spark, FEEDS["orders"], paths, auto_loader=False)
    drop_json(paths, "orders", DAY_1, [JSON_ROWS["orders"]])
    ingest(spark, FEEDS["orders"], paths, auto_loader=False)
    assert spark.table(paths.table).count() == 1


@pytest.mark.parametrize("feed", JSON_FEEDS)
def test_each_feed_reads_its_own_folder_writes_its_own_table_and_keeps_its_own_bookmarks(feed):
    paths = bronze_paths("prod", "landing", "bronze", "ops", feed)
    assert paths.source == f"/Volumes/prod/landing/files/{feed}"
    assert paths.table == f"prod.bronze.{feed}"
    assert paths.checkpoint == f"/Volumes/prod/ops/checkpoints/bronze_{feed}/checkpoint"
    assert paths.schema_location == f"/Volumes/prod/ops/checkpoints/bronze_{feed}/schema"


class FakeSpark:
    def table(self, name):
        return self

    def count(self):
        return 0


@pytest.fixture
def run_main(monkeypatch):
    calls = {"copied": [], "ingested": []}
    monkeypatch.setattr(bronze, "copy_bookmarks", lambda old, new: calls["copied"].append((old, new)))
    monkeypatch.setattr(bronze, "ingest", lambda spark, feed, paths: calls["ingested"].append((feed, paths)))
    monkeypatch.setattr(bronze.SparkSession, "builder", type("B", (), {"getOrCreate": lambda self: FakeSpark()})())

    def run(feed):
        argv = ["--feed", feed, "--catalog", "prod", "--landing-schema", "landing", "--bronze-schema", "bronze"]
        assert bronze.main([*argv, "--ops-schema", "ops"]) == 0
        return calls

    return run


def test_the_job_task_ingests_the_feed_it_is_given(run_main):
    ((feed, paths),) = run_main("orders")["ingested"]
    assert feed == FEEDS["orders"]
    assert paths == bronze_paths("prod", "landing", "bronze", "ops", "orders")


def test_a_new_feed_never_starts_from_the_customers_bookmarks(run_main):
    old = [str(old) for old, _ in run_main("orders")["copied"]]
    assert old == [
        "/Volumes/prod/landing/files/_checkpoints/bronze_orders",
        "/Volumes/prod/landing/files/_schemas/bronze_orders",
    ]


def test_an_unknown_feed_is_refused(run_main):
    with pytest.raises(SystemExit):
        run_main("refunds")


@pytest.fixture
def old_bookmarks(tmp_path):
    old = tmp_path / "landing" / "_checkpoints" / "bronze_customers"
    (old / "sources" / "0").mkdir(parents=True)
    (old / "metadata").write_text('{"id": "stream-1"}')
    (old / "sources" / "0" / "files.db").write_text("customers_2017-01-01.csv")
    return old


def test_the_move_copies_every_bookmark_file_to_the_new_place(tmp_path, old_bookmarks):
    new = tmp_path / "ops" / "checkpoints" / "bronze_customers" / "checkpoint"
    assert copy_bookmarks(old_bookmarks, new) is True
    assert (new / "metadata").read_text() == '{"id": "stream-1"}'
    assert (new / "sources" / "0" / "files.db").read_text() == "customers_2017-01-01.csv"


def test_the_move_keeps_the_old_bookmarks_as_a_backup(tmp_path, old_bookmarks):
    copy_bookmarks(old_bookmarks, tmp_path / "new")
    assert (old_bookmarks / "metadata").exists()


def test_the_move_leaves_no_half_finished_copy_behind(tmp_path, old_bookmarks):
    new = tmp_path / "new"
    copy_bookmarks(old_bookmarks, new)
    assert not (tmp_path / "new.part").exists()


def test_a_later_run_never_overwrites_the_live_bookmarks(tmp_path, old_bookmarks):
    new = tmp_path / "new"
    new.mkdir()
    (new / "metadata").write_text('{"id": "stream-1", "loaded": "day 2 too"}')
    assert copy_bookmarks(old_bookmarks, new) is False
    assert (new / "metadata").read_text() == '{"id": "stream-1", "loaded": "day 2 too"}'


def test_the_move_works_where_folders_have_no_timestamps(tmp_path, old_bookmarks, monkeypatch):
    # On a volume, copying a folder's timestamps failed in staging with "No such file or directory".
    def no_folder_metadata(*args, **kwargs):
        raise FileNotFoundError("folders have no metadata on object storage")

    monkeypatch.setattr("shutil.copystat", no_folder_metadata)
    new = tmp_path / "new"
    assert copy_bookmarks(old_bookmarks, new) is True
    assert (new / "sources" / "0" / "files.db").read_text() == "customers_2017-01-01.csv"


def test_the_move_copies_an_empty_bookmark_folder(tmp_path):
    old = tmp_path / "old"
    (old / "sources").mkdir(parents=True)
    new = tmp_path / "new"
    assert copy_bookmarks(old, new) is True
    assert new.is_dir()


def test_a_brand_new_environment_has_nothing_to_move(tmp_path):
    new = tmp_path / "new"
    assert copy_bookmarks(tmp_path / "never_existed", new) is False
    assert not new.exists()
