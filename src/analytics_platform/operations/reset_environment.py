"""Job task: empty an environment so the source replays from its first day again.

For when the source's data contract changes, e.g. #60 re-dated Olist. Deletes the source's state (the
Olist cache stays), every landing file, Bronze's bookmarks, the Bronze tables, and dbt's Silver and Gold.
Runs as the environment's service principal, which owns that data. It only runs when --confirm repeats
the catalog, so a wrong target fails instead of emptying it.

Usage (job task):
    python reset_environment.py --catalog staging --confirm staging --source-schema source_system \
        --landing-schema landing --bronze-schema bronze --ops-schema ops --silver-schema silver --gold-schema gold
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pyspark.sql import SparkSession

FEEDS = ("customers", "orders", "order_items", "payments", "products", "sellers")


def check_confirmation(confirm: str, catalog: str) -> None:
    if confirm != catalog:
        raise ValueError(f"--confirm must repeat the catalog ({catalog!r}), got {confirm!r}")


def remove(path: Path) -> None:
    """Delete a file, or a folder and everything in it. File by file, because volumes don't support
    every shortcut a local disk does (see #50)."""
    if path.is_dir():
        for child in path.iterdir():
            remove(child)
        path.rmdir()
    else:
        path.unlink()


def clear_files(state: Path, landing: Path, checkpoints: Path) -> list[str]:
    """Delete the source's state files and everything in the landing and checkpoint volumes.
    Returns what it deleted. The volumes themselves and the Olist cache stay."""
    targets = sorted(state.glob("*.json"))
    for volume in (landing, checkpoints):
        if volume.exists():
            targets += sorted(volume.iterdir())
    for target in targets:
        remove(target)
    return [str(target) for target in targets]


def drop_statements(
    catalog: str, bronze_schema: str, ops_schema: str, silver_schema: str, gold_schema: str
) -> list[str]:
    """Bronze's tables (its schema belongs to the bundle), the Gold version log, then dbt's Silver and
    Gold schemas. The rebuilt Gold tables start again at version 0, so the old log would point a
    rollback at the wrong snapshot."""
    tables = [f"DROP TABLE IF EXISTS {catalog}.{bronze_schema}.{feed}" for feed in FEEDS]
    tables.append(f"DROP TABLE IF EXISTS {catalog}.{ops_schema}.gold_versions")
    schemas = [f"DROP SCHEMA IF EXISTS {catalog}.{schema} CASCADE" for schema in (silver_schema, gold_schema)]
    return tables + schemas


def reset(spark: Any, args: argparse.Namespace, volumes: Path) -> dict[str, Any]:
    check_confirmation(args.confirm, args.catalog)
    catalog = volumes / args.catalog
    deleted = clear_files(
        catalog / args.source_schema / "state",
        catalog / args.landing_schema / "files",
        catalog / args.ops_schema / "checkpoints",
    )
    statements = drop_statements(
        args.catalog, args.bronze_schema, args.ops_schema, args.silver_schema, args.gold_schema
    )
    for statement in statements:
        spark.sql(statement)
    return {"event": "environment_reset", "catalog": args.catalog, "deleted": deleted, "statements": statements}


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--confirm", required=True)
    parser.add_argument("--source-schema", required=True)
    parser.add_argument("--landing-schema", required=True)
    parser.add_argument("--bronze-schema", required=True)
    parser.add_argument("--ops-schema", required=True)
    parser.add_argument("--silver-schema", required=True)
    parser.add_argument("--gold-schema", required=True)
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    spark = SparkSession.builder.getOrCreate()
    print(json.dumps(reset(spark, args, Path("/Volumes"))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
