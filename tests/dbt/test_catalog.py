"""#12: the catalogue Silver and Gold models' shape, checked offline with `dbt parse` (no warehouse needed).

Their behaviour is checked by the unit tests in dbt/models/silver/_silver_catalog.yml and
dbt/models/gold/_gold_catalog.yml, which run on Databricks in dev and in CI.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

DBT = Path(__file__).resolve().parents[2] / "dbt"


def manifest(target):
    env = {**os.environ, "DBT_PROFILES_DIR": str(DBT)}
    subprocess.run(
        ["dbt", "parse", "--target", target, "--vars", "{dev_user: tom}", "--quiet"], cwd=DBT, check=True, env=env
    )
    return json.loads((DBT / "target" / "manifest.json").read_text())


SILVER = ["stg_products", "stg_sellers", "catalog_quarantine"]


@pytest.fixture(scope="module")
def nodes():
    return manifest("dev")["nodes"]


@pytest.mark.parametrize("model", [*SILVER, "dim_product", "dim_seller"])
def test_each_catalog_model_is_rebuilt_every_run(nodes, model):
    # Small, slow-growing data: a full reread costs seconds, so no incremental late-data rules.
    assert nodes[f"model.analytics_platform.{model}"]["config"]["materialized"] == "table"


@pytest.mark.parametrize(
    ("model", "feeds"),
    [("stg_products", ["products"]), ("stg_sellers", ["sellers"]), ("catalog_quarantine", ["products", "sellers"])],
)
def test_each_catalog_silver_model_reads_its_bronze_feeds(nodes, model, feeds):
    parents = nodes[f"model.analytics_platform.{model}"]["depends_on"]["nodes"]
    assert sorted(parents) == [f"source.analytics_platform.bronze.{feed}" for feed in feeds]


def test_the_category_translation_is_a_seed_of_olists_lookup_file(nodes):
    seed = nodes["seed.analytics_platform.product_category_name_translation"]
    assert seed["schema"].endswith("reference")
    parents = nodes["model.analytics_platform.dim_product"]["depends_on"]["nodes"]
    assert sorted(parents) == [
        "model.analytics_platform.stg_products",
        "seed.analytics_platform.product_category_name_translation",
    ]
