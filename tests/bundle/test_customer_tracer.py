"""Ticket 04's offline checks: the tracer job's shape, and where dbt builds each model.

`dbt parse` resolves every model's schema through generate_schema_name without a
warehouse connection, so these run anywhere, CI included.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DBT = ROOT / "dbt"


def tracer_job():
    resources = yaml.safe_load((ROOT / "resources" / "pipeline" / "customer_tracer_job.yml").read_text())["resources"]
    return {task["task_key"]: task for task in resources["jobs"]["customer_tracer"]["tasks"]}


def manifest(target, dev_user="tom"):
    subprocess.run(
        ["dbt", "parse", "--target", target, "--vars", f"{{dev_user: {dev_user}}}", "--quiet"],
        cwd=DBT,
        check=True,
        env={**os.environ, "DBT_PROFILES_DIR": str(DBT)},
    )
    return json.loads((DBT / "target" / "manifest.json").read_text())


def schema_of(manifest_json, model):
    return manifest_json["nodes"][f"model.analytics_platform.{model}"]["schema"]


FEEDS = ["customers", "order_items", "orders", "payments"]


def test_tasks_run_bronze_then_record_then_dbt():
    tasks = tracer_job()
    assert sorted(dep["task_key"] for dep in tasks["record_gold_versions"]["depends_on"]) == [
        "bronze_customers",
        "bronze_order_items",
        "bronze_orders",
        "bronze_payments",
    ]
    assert tasks["dbt"]["depends_on"] == [{"task_key": "record_gold_versions"}]


@pytest.mark.parametrize("feed", FEEDS)
def test_each_feed_has_its_own_bronze_task_running_in_parallel(feed):
    task = tracer_job()[f"bronze_{feed}"]
    assert "depends_on" not in task
    assert task["spark_python_task"]["python_file"] == "../../src/analytics_platform/ingestion/bronze.py"
    parameters = task["spark_python_task"]["parameters"]
    assert parameters[parameters.index("--feed") + 1] == feed
    assert parameters[parameters.index("--ops-schema") + 1] == "${resources.schemas.ops.name}"


def test_the_ops_schema_has_a_volume_for_the_pipelines_bookmarks():
    storage = yaml.safe_load((ROOT / "resources" / "pipeline" / "storage.yml").read_text())["resources"]
    checkpoints = [volume for volume in storage["volumes"].values() if volume["name"] == "checkpoints"]
    assert checkpoints == [
        {
            "catalog_name": "${var.catalog}",
            "schema_name": "${resources.schemas.ops.name}",
            "name": "checkpoints",
            "volume_type": "MANAGED",
        }
    ]


def test_dbt_task_builds_the_project_for_the_deployed_target():
    dbt_task = tracer_job()["dbt"]["dbt_task"]
    assert dbt_task["project_directory"] == "../../dbt"
    # Databricks only reads our profiles.yml when no warehouse_id is set on the task.
    assert dbt_task["profiles_directory"] == "."
    assert "warehouse_id" not in dbt_task
    build = [command for command in dbt_task["commands"] if command.startswith("dbt build")]
    assert len(build) == 1
    assert "--target ${bundle.target}" in build[0]


@pytest.mark.parametrize(
    ("model", "layer"), [("stg_customer_versions", "silver"), ("stg_customers", "silver"), ("dim_customer", "gold")]
)
def test_dev_builds_in_your_own_schemas(model, layer):
    assert schema_of(manifest("dev"), model) == f"dbt_tom_{layer}"


@pytest.mark.parametrize("target", ["staging", "prod"])
def test_staging_and_prod_build_in_the_shared_layer_schemas(target):
    built = manifest(target)
    assert schema_of(built, "stg_customers") == "silver"
    assert schema_of(built, "dim_customer") == "gold"


def test_dbt_reads_the_bronze_table_the_job_writes():
    source = manifest("dev")["sources"]["source.analytics_platform.bronze.customers"]
    assert (source["database"], source["schema"], source["name"]) == ("dev", "dbt_tom_bronze", "customers")


def test_dim_customer_is_built_from_every_customer_version_with_the_key_macro():
    nodes = manifest("dev")["nodes"]
    dim = nodes["model.analytics_platform.dim_customer"]["depends_on"]
    assert dim["nodes"] == ["model.analytics_platform.stg_customer_versions"]
    assert "macro.analytics_platform.surrogate_key" in dim["macros"]
    latest = nodes["model.analytics_platform.stg_customers"]["depends_on"]["nodes"]
    assert latest == ["model.analytics_platform.stg_customer_versions"]
