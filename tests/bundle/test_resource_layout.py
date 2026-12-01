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
