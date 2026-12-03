"""Ticket 42: the simulated upstream exports on its own schedule, and the pipeline starts when a file lands."""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
LANDING = "/Volumes/${var.catalog}/${resources.schemas.landing.name}/files"
SOURCE_VOLUME = "/Volumes/${var.catalog}/${resources.schemas.source.name}/state"


def resources():
    merged: dict = {}
    for path in sorted((ROOT / "resources").glob("*/*.yml")):
        for kind, items in (yaml.safe_load(path.read_text()).get("resources") or {}).items():
            merged.setdefault(kind, {}).update(items or {})
    return merged


def job(name):
    return resources()["jobs"][name]


def argument(parameters, flag):
    return parameters[parameters.index(flag) + 1]


def source_task(key="generate_customer_drop"):
    (task,) = [task for task in job("source_system")["tasks"] if task["task_key"] == key]
    return task


def source_parameters(key="generate_customer_drop"):
    return source_task(key)["spark_python_task"]["parameters"]


@pytest.mark.parametrize(
    ("key", "script"),
    [
        ("generate_customer_drop", "customer_drops"),
        ("generate_order_drops", "order_drops"),
        ("generate_catalog_drops", "catalog_drops"),
    ],
)
def test_the_source_system_is_its_own_job_exporting_to_the_landing_volume(key, script):
    task = source_task(key)
    assert task["spark_python_task"]["python_file"] == f"../../src/source_system/{script}.py"
    assert argument(source_parameters(key), "--out") == LANDING
    assert argument(source_parameters(key), "--run-date") == "{{job.start_time.iso_date}}"
    # The feeds export independently, so neither waits on the other.
    assert "depends_on" not in task


def test_each_feed_keeps_its_own_state_file():
    keys = ("generate_customer_drop", "generate_order_drops", "generate_catalog_drops")
    states = {argument(source_parameters(key), "--state") for key in keys}
    assert states == {f"{SOURCE_VOLUME}/state.json", f"{SOURCE_VOLUME}/orders.json", f"{SOURCE_VOLUME}/catalog.json"}


def test_the_source_keeps_its_state_and_cache_in_its_own_volume():
    volume = resources()["volumes"]["source_state"]
    assert volume["schema_name"] == "${resources.schemas.source.name}"
    assert volume["name"] == "state"
    assert argument(source_parameters(), "--state").startswith(f"{SOURCE_VOLUME}/")
    assert argument(source_parameters(), "--cache").startswith(f"{SOURCE_VOLUME}/")


def test_the_pipeline_no_longer_generates_data():
    for task in job("customer_tracer")["tasks"]:
        assert "source_system" not in task.get("spark_python_task", {}).get("python_file", "")


def test_the_source_exports_on_its_own_daily_schedule():
    schedule = job("source_system")["schedule"]
    assert schedule["timezone_id"] == "UTC"
    # No pause_status: an explicit UNPAUSED would stop dev mode pausing it, so dev would export daily.
    assert "pause_status" not in schedule
    # "seconds minutes hours day month weekday": every day of every month.
    assert schedule["quartz_cron_expression"].split()[3:] == ["*", "*", "?"]


def test_the_pipeline_starts_when_any_feeds_file_lands():
    tracer = job("customer_tracer")
    assert "schedule" not in tracer
    assert "pause_status" not in tracer["trigger"]
    # The whole landing folder: the job now loads every feed, and its bookmarks moved out in #45.
    file_arrival = tracer["trigger"]["file_arrival"]
    assert file_arrival["url"] == f"{LANDING}/"
    # The feeds land a few seconds apart, so wait for a quiet minute and start once, not 4 times.
    assert file_arrival["wait_after_last_change_seconds"] >= 60


def test_only_dev_pauses_the_schedules():
    targets = yaml.safe_load((ROOT / "databricks.yml").read_text())["targets"]
    assert targets["dev"]["mode"] == "development"
    assert {targets[name]["mode"] for name in ("staging", "prod")} == {"production"}
    assert all("trigger_pause_status" not in str(target.get("presets", {})) for target in targets.values())


def test_deploys_ship_code_and_never_run_the_source():
    assert "source_system" not in (ROOT / ".github" / "workflows" / "deploy.yml").read_text()
