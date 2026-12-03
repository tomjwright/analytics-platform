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


# Each File Drop's columns, all read as strings, even JSON numbers.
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
PRODUCT_SCHEMA = strings(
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
)
SELLER_SCHEMA = strings("seller_id", "seller_zip_code_prefix", "seller_city", "seller_state", "updated_at")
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
        Feed("products", "csv", PRODUCT_SCHEMA),
        Feed("sellers", "csv", SELLER_SCHEMA),
    ]
}


@dataclass(frozen=True)
class BronzePaths:
    source: str  # the folder Auto Loader watches
    table: str  # catalog.schema.table
    checkpoint: str  # where the stream records which files it has loaded
    schema_location: str  # where Auto Loader records the schema it inferred


def bronze_paths(catalog: str, landing_schema: str, bronze_schema: str, ops_schema: str, feed: str) -> BronzePaths:
    """Where one feed's stream reads, writes, and keeps its bookmarks."""
    landing_volume = f"/Volumes/{catalog}/{landing_schema}/files/{feed}"
    ops_volume = f"/Volumes/{catalog}/{ops_schema}/checkpoints/bronze_{feed}"
    return BronzePaths(
        source=landing_volume,
        table=f"{catalog}.{bronze_schema}.{feed}",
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

    if auto_loader:
        return (
            spark.readStream.format("cloudFiles")
            .option("cloudFiles.format", feed.file_format)
            .option("cloudFiles.schemaLocation", schema_location)
            .option("cloudFiles.schemaEvolutionMode", "rescue")
            # Don't turn the ingest_date=... folder into a column: it isn't in the Bronze table (_file_drop_date is).
            .option("cloudFiles.partitionColumns", "")
            .option("header", "true")
            .load(source)
        )
    else:
        return spark.readStream.format(feed.file_format).option("header", "true").schema(feed.schema).load(source)


def with_ingest_metadata(df: DataFrame) -> DataFrame:

    return (
        df.withColumn("_ingested_at", current_timestamp())
        .withColumn(
            "_file_drop_date",
            to_date(regexp_extract(col("_metadata.file_path"), r"ingest_date=(\d{4}-\d{2}-\d{2})", 1), "yyyy-MM-dd"),
        )
        .withColumn("_source_file", col("_metadata.file_path"))
    )


def bronze_table_ddl(feed: Feed, table: str) -> str:
    """The feed's empty Bronze table, unless it exists. ingest and dbt_ci both run it, so dbt finds it early (#47)."""
    columns = [f"{field.name} STRING" for field in feed.schema.fields]
    columns += [
        "_rescued_data STRING",
        "_source_file STRING NOT NULL",
        "_ingested_at TIMESTAMP",
        "_file_drop_date DATE",
    ]
    return f"CREATE TABLE IF NOT EXISTS {table} ({', '.join(columns)}) PARTITIONED BY (_file_drop_date)"


def ingest(spark: SparkSession, feed: Feed, paths: BronzePaths, auto_loader: bool = True) -> None:

    spark.sql(bronze_table_ddl(feed, paths.table))
    if not Path(paths.source).exists():
        return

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
    parser.add_argument("--feed", required=True, choices=list(FEEDS.keys()))
    args = parser.parse_args(argv)

    paths = bronze_paths(args.catalog, args.landing_schema, args.bronze_schema, args.ops_schema, args.feed)
    old_volume = Path(f"/Volumes/{args.catalog}/{args.landing_schema}/files")

    copy_bookmarks(old_volume / "_checkpoints" / f"bronze_{args.feed}", Path(paths.checkpoint))
    copy_bookmarks(old_volume / "_schemas" / f"bronze_{args.feed}", Path(paths.schema_location))
    spark = SparkSession.builder.getOrCreate()
    ingest(spark, FEEDS[args.feed], paths)
    log = {"event": "bronze_ingest", "table": paths.table, "rows": spark.table(paths.table).count()}
    print(json.dumps(log))
    return 0


if __name__ == "__main__":
    exit_code = main(sys.argv[1:])
    if exit_code != 0:
        sys.exit(exit_code)
