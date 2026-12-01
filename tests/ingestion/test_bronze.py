"""Seam 1: a File Drop in, a Bronze Delta table out, on a local Spark session.

Spark needs Java 17+, so the Spark tests skip when `java` isn't on the PATH. Run them in
WSL (or CI), where it is. The first run downloads the Delta jars, so allow a minute.
"""

import uuid
from datetime import date
from pathlib import Path

import pytest

from analytics_platform.ingestion.bronze import METADATA_COLUMNS, BronzePaths, bronze_paths, copy_bookmarks, ingest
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


@pytest.fixture
def paths(tmp_path):
    return BronzePaths(
        source=str(tmp_path / "landing" / "customers"),
        table=f"bronze_customers_{uuid.uuid4().hex[:8]}",
        checkpoint=str(tmp_path / "_checkpoints" / "customers"),
        schema_location=str(tmp_path / "_schemas" / "customers"),
    )


def drop(paths, day, rows):
    write_drop(Path(paths.source).parent, day, rows)


def test_bronze_keeps_every_row_including_duplicates_and_malformed(spark, paths):
    drop(paths, DAY_1, DROP_1)
    ingest(spark, paths, auto_loader=False)
    assert spark.table(paths.table).count() == 3


def test_rows_carry_file_name_ingest_timestamp_and_file_drop_date(spark, paths):
    drop(paths, DAY_1, DROP_1)
    ingest(spark, paths, auto_loader=False)
    row = spark.table(paths.table).first()
    assert set(METADATA_COLUMNS) <= set(spark.table(paths.table).columns)
    assert row["_source_file"].endswith("ingest_date=2017-01-01/customers_2017-01-01.csv")
    assert row["_ingested_at"] is not None
    assert row["_file_drop_date"] == DAY_1


def test_rerunning_on_the_same_file_drop_adds_no_rows(spark, paths):
    drop(paths, DAY_1, DROP_1)
    ingest(spark, paths, auto_loader=False)
    ingest(spark, paths, auto_loader=False)
    assert spark.table(paths.table).count() == 3


def test_a_new_file_drop_adds_only_its_own_rows(spark, paths):
    drop(paths, DAY_1, DROP_1)
    ingest(spark, paths, auto_loader=False)
    drop(paths, DAY_2, DROP_2)
    ingest(spark, paths, auto_loader=False)
    days = spark.table(paths.table).groupBy("_file_drop_date").count().collect()
    assert {row["_file_drop_date"]: row["count"] for row in days} == {DAY_1: 3, DAY_2: 1}


def test_bronze_is_partitioned_by_file_drop_date(spark, paths):
    drop(paths, DAY_1, DROP_1)
    ingest(spark, paths, auto_loader=False)
    detail = spark.sql(f"DESCRIBE DETAIL {paths.table}").first()
    assert detail["partitionColumns"] == ["_file_drop_date"]


def test_bronze_paths_read_the_landing_volume_and_write_the_bronze_schema():
    paths = bronze_paths("dev", "dbt_tom_landing", "dbt_tom_bronze", "dbt_tom_ops")
    assert paths.source == "/Volumes/dev/dbt_tom_landing/files/customers"
    assert paths.table == "dev.dbt_tom_bronze.customers"


def test_the_pipelines_bookmarks_live_in_its_own_checkpoints_volume():
    paths = bronze_paths("dev", "dbt_tom_landing", "dbt_tom_bronze", "dbt_tom_ops")
    assert paths.checkpoint == "/Volumes/dev/dbt_tom_ops/checkpoints/bronze_customers/checkpoint"
    assert paths.schema_location == "/Volumes/dev/dbt_tom_ops/checkpoints/bronze_customers/schema"


@pytest.mark.parametrize("catalog", ["dev", "staging", "prod"])
def test_nothing_the_pipeline_writes_is_in_the_sources_landing_volume(catalog):
    # The landing volume belongs to the source team, who may clean it up or give us read-only access.
    paths = bronze_paths(catalog, "landing", "bronze", "ops")
    for path in (paths.checkpoint, paths.schema_location):
        assert path.startswith(f"/Volumes/{catalog}/ops/")
        assert "/landing/" not in path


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
