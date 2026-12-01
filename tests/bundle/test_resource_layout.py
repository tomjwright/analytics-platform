"""Storage lives in storage.yml and jobs in *_job.yml, so a job file never creates storage."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def kinds(path):
    return set(yaml.safe_load(path.read_text())["resources"])


def test_job_files_only_define_jobs_and_storage_files_only_define_storage():
    for path in (ROOT / "resources").glob("*/*_job.yml"):
        assert kinds(path) == {"jobs"}, path
    for path in (ROOT / "resources").glob("*/storage.yml"):
        assert kinds(path) <= {"schemas", "volumes"}, path


def test_no_two_resources_share_a_key():
    # The bundle refuses a job and a schema with the same key, even though they are different kinds.
    keys = [
        key
        for path in (ROOT / "resources").glob("*/*.yml")
        for items in yaml.safe_load(path.read_text())["resources"].values()
        for key in items
    ]
    assert len(keys) == len(set(keys))
