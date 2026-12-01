"""Bronze ingest for the source's File Drops (ADR 0003): Customers, Orders, Order Items and Payments.

Each feed has its own folder in the landing volume and its own Bronze Delta table. One job task
per feed loads every new file in that folder, using Auto Loader on Databricks and Spark's plain
file stream in local tests. Bronze keeps every row exactly as it arrived (duplicates and malformed
rows too) plus three ingest metadata columns; cleaning is Silver's job.

Usage (job task):
    python bronze.py --feed orders --catalog dev --landing-schema landing --bronze-schema bronze --ops-schema ops
"""

import argparse
import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.functions import col, current_timestamp, regexp_extract, to_date
from pyspark.sql.types import StringType, StructField, StructType


def strings(*names: str) -> StructType:
    return StructType([StructField(name, StringType()) for name in names])


# Each File Drop's columns, all read as strings, even JSON numbers. Question for the interview
# log: why should Bronze never cast types?
CUSTOMER_SCHEMA = strings("customer_unique_id", "zip_code_prefix", "city", "state", "updated_at")
ORDER_SCHEMA = strings(
    "order_id",
    "customer_unique_id",
    "order_status",
    "order_purchase_timestamp",
    "order_approved_at",
    "order_delivered_carrier_date",
    "order_delivered_customer_date",
    "order_estimated_delivery_date",
    "updated_at",
)
ORDER_ITEM_SCHEMA = strings(
    "order_id",
    "order_item_id",
    "product_id",
    "seller_id",
    "shipping_limit_date",
    "price",
    "freight_value",
    "updated_at",
)
PAYMENT_SCHEMA = strings(
    "order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value", "updated_at"
)
METADATA_COLUMNS = ["_source_file", "_ingested_at", "_file_drop_date"]


@dataclass(frozen=True)
class Feed:
    name: str  # its landing folder and its Bronze table, e.g. "orders"
    file_format: str  # "csv" or "json"
    schema: StructType  # the columns the source promises to send


FEEDS = {
    feed.name: feed
    for feed in [
        Feed("customers", "csv", CUSTOMER_SCHEMA),
        Feed("orders", "json", ORDER_SCHEMA),
        Feed("order_items", "json", ORDER_ITEM_SCHEMA),
        Feed("payments", "json", PAYMENT_SCHEMA),
    ]
}


@dataclass(frozen=True)
class BronzePaths:
    source: str  # the folder Auto Loader watches
    table: str  # catalog.schema.table
    checkpoint: str  # where the stream records which files it has loaded
    schema_location: str  # where Auto Loader records the schema it inferred


def bronze_paths(catalog: str, landing_schema: str, bronze_schema: str, ops_schema: str, feed: str) -> BronzePaths:
    """Where one feed's stream reads, writes, and keeps its bookmarks.

    TODO(#10): replace the hard-coded "customers" with the feed's name, in all 3 places.
    Customers' paths must not change: prod's bookmarks already live at bronze_customers.
    """
    landing_volume = f"/Volumes/{catalog}/{landing_schema}/files/customers"
    ops_volume = f"/Volumes/{catalog}/{ops_schema}/checkpoints/bronze_customers"
    return BronzePaths(
        source=landing_volume,
        table=f"{catalog}.{bronze_schema}.customers",
        checkpoint=f"{ops_volume}/checkpoint",
        schema_location=f"{ops_volume}/schema",
    )


def copy_bookmarks(old: Path, new: Path) -> bool:
    """One-off move (#45): copy a bookmark folder from the landing volume to the ops volume.

    Auto Loader with an empty bookmark folder reloads every file, so the first run after the move
    must find the old bookmarks already in the new place. The old folder stays as a backup.
    Returns True if it copied.

    Copies file contents only. Volumes are object storage, where folders aren't real, so copying
    a folder's timestamps (as `shutil.copytree` does) can fail with "No such file or directory".
    """
    if not old.exists() or new.exists():
        return False
    partial = new.with_name(f"{new.name}.part")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    for file in old.rglob("*"):
        if file.is_file():
            target = partial / file.relative_to(old)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
    partial.rename(new)
    return True


def read_drops(spark: SparkSession, feed: Feed, source: str, schema_location: str, auto_loader: bool) -> DataFrame:
    # TODO(#10): read the feed's own file format and, in local tests, its own schema.
    # - Replace the hard-coded "csv" (2 places) with feed.file_format, and CUSTOMER_SCHEMA with feed.schema.
    # - The header option only matters for CSV; JSON ignores it, so keeping it is fine.
    # - Auto Loader reads JSON values as strings too, unless you ask it to infer types.

    if auto_loader:
        return (
            spark.readStream.format("cloudFiles")
            .option("cloudFiles.format", "csv")
            .option("cloudFiles.schemaLocation", schema_location)
            .option("cloudFiles.schemaEvolutionMode", "rescue")
            .option("header", "true")
            .load(source)
        )
    else:
        return spark.readStream.format("csv").option("header", "true").schema(CUSTOMER_SCHEMA).load(source)


def with_ingest_metadata(df: DataFrame) -> DataFrame:
    # TODO(ticket 04): add the METADATA_COLUMNS.
    # - Every file-based DataFrame has a hidden `_metadata` struct; `_metadata.file_path` is the file's path.
    # - _ingested_at: when this load ran. _file_drop_date: the date in `ingest_date=YYYY-MM-DD`, as a date.

    return (
        df.withColumn("_ingested_at", current_timestamp())
        .withColumn(
            "_file_drop_date",
            to_date(regexp_extract(col("_metadata.file_path"), r"ingest_date=(\d{4}-\d{2}-\d{2})", 1), "yyyy-MM-dd"),
        )
        .withColumn("_source_file", col("_metadata.file_path"))
    )


def create_empty_table(spark: SparkSession, feed: Feed, table: str) -> None:
    """Create the feed's Bronze table with no rows, unless it already exists.

    So dbt finds the table even before the source has sent its first file (#47).

    TODO(#10):
    - The table's columns: the feed's schema, then `_rescued_data` (string; Auto Loader puts
      columns it doesn't expect there), then the METADATA_COLUMNS: `_source_file` (string),
      `_ingested_at` (timestamp) and `_file_drop_date` (date).
    - Hint: StructType(feed.schema.fields + [StructField(...), ...]) builds the combined schema.
    - Write an empty DataFrame with it: spark.createDataFrame([], schema).write
      partitioned by _file_drop_date, with mode("ignore"), which does nothing if the table exists.
      Then .saveAsTable(table).
    """
    raise NotImplementedError


def ingest(spark: SparkSession, feed: Feed, paths: BronzePaths, auto_loader: bool = True) -> None:
    # TODO(ticket 04): stream read_drops -> with_ingest_metadata into paths.table, then wait for it.
    # - writeStream with a checkpointLocation, partitioned by _file_drop_date.
    # - trigger(availableNow=True): load every file not yet in the checkpoint, then stop.
    # - .toTable(...) starts the query; .awaitTermination() blocks until it finishes.

    # TODO(#10), before reading:
    # - Call create_empty_table first, so the table exists whatever happens next.
    # - If the feed's landing folder doesn't exist yet (Path(paths.source).exists()), return: the
    #   source hasn't sent anything, and Spark fails on a folder that isn't there.

    drops = read_drops(spark, feed, paths.source, paths.schema_location, auto_loader)
    drops_with_metadata = with_ingest_metadata(drops)

    query = (
        drops_with_metadata.writeStream.option("checkpointLocation", paths.checkpoint)
        .partitionBy("_file_drop_date")
        .trigger(availableNow=True)
        .toTable(paths.table)
    )

    query.awaitTermination()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--landing-schema", required=True)
    parser.add_argument("--bronze-schema", required=True)
    parser.add_argument("--ops-schema", required=True)
    # TODO(#10): add a required --feed flag, limited to the names in FEEDS (argparse's `choices=`).
    args = parser.parse_args(argv)

    # TODO(#10): pass the feed's name to bronze_paths, and FEEDS[args.feed] to ingest.
    paths = bronze_paths(args.catalog, args.landing_schema, args.bronze_schema, args.ops_schema)
    old_volume = Path(f"/Volumes/{args.catalog}/{args.landing_schema}/files")
    # TODO(#10): use bronze_<feed> in both old paths, not bronze_customers. Otherwise the orders
    # stream would start from a copy of the customers stream's bookmarks. Feeds that never had
    # old bookmarks (every feed but customers) then have nothing to copy, so it's a no-op.
    copy_bookmarks(old_volume / "_checkpoints" / "bronze_customers", Path(paths.checkpoint))
    copy_bookmarks(old_volume / "_schemas" / "bronze_customers", Path(paths.schema_location))
    spark = SparkSession.builder.getOrCreate()
    ingest(spark, paths)
    log = {"event": "bronze_ingest", "table": paths.table, "rows": spark.table(paths.table).count()}
    print(json.dumps(log))
    return 0


if __name__ == "__main__":
    exit_code = main(sys.argv[1:])
    if exit_code != 0:
        sys.exit(exit_code)
