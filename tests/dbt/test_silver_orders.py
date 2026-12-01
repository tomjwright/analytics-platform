"""#10: the Order Silver models' shape, checked offline with `dbt parse` (no warehouse needed).

The models' behaviour is checked by the unit tests in dbt/models/silver/_silver_orders.yml, which
run on Databricks: `dbt build --select stg_orders+ stg_order_items+ stg_payments+` in dev, and in CI.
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


GRAINS = {
    "stg_orders": "order_id",
    "stg_order_items": ["order_id", "order_item_id"],
    "stg_payments": ["order_id", "payment_sequential"],
}


@pytest.fixture(scope="module")
def nodes():
    return manifest("dev")["nodes"]


@pytest.mark.parametrize(("model", "grain"), GRAINS.items())
def test_each_order_silver_model_merges_on_its_grain(nodes, model, grain):
    config = nodes[f"model.analytics_platform.{model}"]["config"]
    assert config["materialized"] == "incremental"
    assert config["incremental_strategy"] == "merge"
    assert config["unique_key"] == grain


@pytest.mark.parametrize("model", [*GRAINS, "order_quarantine"])
def test_each_order_silver_model_reads_bronze(nodes, model):
    sources = nodes[f"model.analytics_platform.{model}"]["depends_on"]["nodes"]
    assert any(node.startswith("source.analytics_platform.bronze.") for node in sources)


def test_the_quarantine_is_rebuilt_every_run(nodes):
    # A table, not incremental: an item whose late Order has since arrived must leave the quarantine.
    assert nodes["model.analytics_platform.order_quarantine"]["config"]["materialized"] == "table"
