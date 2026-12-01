"""Bronze ingest for Customer File Drops (ADR 0003).

Loads every new CSV under the landing volume's `customers/` folder into one Bronze
Delta table, using Auto Loader on Databricks and Spark's plain file stream in local
tests. Bronze keeps every row exactly as it arrived (duplicates and malformed rows
too) plus three ingest metadata columns; cleaning is Silver's job.

Usage (job task): python bronze.py --catalog dev --landing-schema landing --bronze-schema bronze
"""

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.functions import col, current_timestamp, regexp_extract, to_date
from pyspark.sql.types import StringType, StructField, StructType

# The File Drop's columns, all read as strings. Question for the interview log:
# why should Bronze never cast types?
CUSTOMER_SCHEMA = StructType(
    [
        StructField("customer_unique_id", StringType()),
        StructField("zip_code_prefix", StringType()),
        StructField("city", StringType()),
        StructField("state", StringType()),
        StructField("updated_at", StringType()),
    ]
)
METADATA_COLUMNS = ["_source_file", "_ingested_at", "_file_drop_date"]


@dataclass(frozen=True)
class BronzePaths:
    source: str  # the folder Auto Loader watches
    table: str  # catalog.schema.table
    checkpoint: str  # where the stream records which files it has loaded
    schema_location: str  # where Auto Loader records the schema it inferred


def bronze_paths(catalog: str, landing_schema: str, bronze_schema: str, ops_schema: str) -> BronzePaths:
    """Where the customers stream reads, writes, and keeps its bookmarks."""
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
    must find the old bookmarks already in the new place. Returns True if it copied.

    TODO(#45):
    - Nothing to copy (old doesn't exist, e.g. a brand-new environment): do nothing.
    - Already moved (new exists): do nothing. A later run must never overwrite the live
      bookmarks with the stale old ones.
    - Otherwise copy the whole folder, all subfolders included. Copy into `<new>.part` first,
      then rename it to `new`, as save_state does, so a crash mid-copy never leaves a half
      bookmark folder that the next run would treat as "already moved".
    - Leave old where it is: it's the backup until the move is proven in staging and prod.
    Docs: https://docs.python.org/3/library/shutil.html#shutil.copytree
    """
    raise NotImplementedError


def read_drops(spark: SparkSession, source: str, schema_location: str, auto_loader: bool) -> DataFrame:
    # TODO(ticket 04): return a streaming DataFrame over the CSVs under source.
    # - Both paths: spark.readStream, with the CSV header option.
    # - auto_loader=True: format "cloudFiles", plus cloudFiles.format and cloudFiles.schemaLocation.
    #   Auto Loader reads CSV columns as strings unless you ask it to infer types.
    # - auto_loader=False (local tests): format "csv" with .schema(CUSTOMER_SCHEMA), because a
    #   plain file stream can't infer a schema.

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


def ingest(spark: SparkSession, paths: BronzePaths, auto_loader: bool = True) -> None:
    # TODO(ticket 04): stream read_drops -> with_ingest_metadata into paths.table, then wait for it.
    # - writeStream with a checkpointLocation, partitioned by _file_drop_date.
    # - trigger(availableNow=True): load every file not yet in the checkpoint, then stop.
    # - .toTable(...) starts the query; .awaitTermination() blocks until it finishes.

    drops = read_drops(spark, paths.source, paths.schema_location, auto_loader)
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
    args = parser.parse_args(argv)

    paths = bronze_paths(args.catalog, args.landing_schema, args.bronze_schema, args.ops_schema)
    # TODO(#45): before the stream starts, copy_bookmarks for both folders. The old ones were
    # /Volumes/<catalog>/<landing_schema>/files/_checkpoints/bronze_customers  -> paths.checkpoint
    # /Volumes/<catalog>/<landing_schema>/files/_schemas/bronze_customers      -> paths.schema_location
    spark = SparkSession.builder.getOrCreate()
    ingest(spark, paths)
    log = {"event": "bronze_ingest", "table": paths.table, "rows": spark.table(paths.table).count()}
    print(json.dumps(log))
    return 0


if __name__ == "__main__":
    exit_code = main(sys.argv[1:])
    if exit_code != 0:
        sys.exit(exit_code)
