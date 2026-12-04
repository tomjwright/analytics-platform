"""Offline checks for the reset workflow and job: who can start it, and what it runs in which order."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
RESET = yaml.safe_load((ROOT / ".github" / "workflows" / "reset.yml").read_text())
JOB = yaml.safe_load((ROOT / "resources" / "pipeline" / "reset_environment_job.yml").read_text())


def test_reset_is_started_by_hand_for_staging_or_prod_only():
    target = RESET[True]["workflow_dispatch"]["inputs"]["target"]
    assert target["required"] is True
    assert target["options"] == ["staging", "prod"]


def test_reset_runs_in_the_targets_environment_so_prod_waits_for_approval():
    assert RESET["jobs"]["reset"]["environment"] == "${{ inputs.target }}"
    assert RESET["concurrency"] == {"group": "deploy", "cancel-in-progress": False}


def test_reset_empties_then_replays_the_source_then_rebuilds_the_pipeline():
    steps = [step["run"] for step in RESET["jobs"]["reset"]["steps"] if "run" in step]
    assert steps == [
        'databricks bundle deploy --target "$TARGET"',
        'databricks bundle run reset_environment --target "$TARGET" --params "confirm=$TARGET"',
        'databricks bundle run source_system --target "$TARGET"',
        'databricks bundle run customer_tracer --target "$TARGET"',
    ]


def test_the_reset_job_must_be_told_which_catalog_it_empties():
    job = JOB["resources"]["jobs"]["reset_environment"]
    assert job["parameters"] == [{"name": "confirm", "default": ""}]
    params = job["tasks"][0]["spark_python_task"]["parameters"]
    assert params[params.index("--confirm") + 1] == "{{job.parameters.confirm}}"
    assert params[params.index("--catalog") + 1] == "${var.catalog}"
