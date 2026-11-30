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

ROOT = Path(__file__).resolve().parent.parent
DBT = ROOT / "dbt"


def tracer_job_definition():
    resources = yaml.safe_load((ROOT / "resources" / "customer_tracer_job.yml").read_text())["resources"]
    return resources["jobs"]["customer_tracer"]


def tracer_job():
    return {task["task_key"]: task for task in tracer_job_definition()["tasks"]}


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


def test_tasks_run_generate_then_bronze_then_record_then_dbt():
    tasks = tracer_job()
    assert tasks["bronze_customers"]["depends_on"] == [{"task_key": "generate_customer_drop"}]
    assert tasks["record_gold_versions"]["depends_on"] == [{"task_key": "bronze_customers"}]
    assert tasks["dbt"]["depends_on"] == [{"task_key": "record_gold_versions"}]


def test_dbt_task_builds_the_project_for_the_deployed_target():
    dbt_task = tracer_job()["dbt"]["dbt_task"]
    assert dbt_task["project_directory"] == "../dbt"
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


def test_the_job_runs_daily_on_a_bundle_schedule():
    schedule = tracer_job_definition()["schedule"]
    _, _, hours, day_of_month, month, day_of_week = schedule["quartz_cron_expression"].split()[:6]
    assert hours.isdigit(), "one fixed hour a day"
    assert (day_of_month, month, day_of_week) == ("*", "*", "?"), "every day"
    assert schedule["timezone_id"] == "UTC"
    assert schedule["pause_status"] == "${var.schedule_pause_status}"


def test_only_staging_unpauses_the_schedule():
    bundle = yaml.safe_load((ROOT / "databricks.yml").read_text())
    assert bundle["variables"]["schedule_pause_status"]["default"] == "PAUSED"
    targets = {name: target.get("variables", {}) for name, target in bundle["targets"].items()}
    assert targets["staging"]["schedule_pause_status"] == "UNPAUSED"
    assert targets["prod"].get("schedule_pause_status", "PAUSED") == "PAUSED", "the generator never runs in prod"


def test_the_generator_gets_the_run_date_not_a_day_count():
    parameters = tracer_job()["generate_customer_drop"]["spark_python_task"]["parameters"]
    assert parameters[parameters.index("--run-date") + 1] == "{{job.start_time.iso_date}}"
    assert "--days" not in parameters
