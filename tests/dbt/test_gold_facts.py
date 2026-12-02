"""#12: the Gold facts' shape, checked offline with `dbt parse` (no warehouse needed).

Their behaviour is checked by the unit tests in dbt/models/gold/_gold_facts.yml, which run on
Databricks: `dbt build --select fct_order_items fct_payments fct_orders` in dev, and in CI.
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


FACTS = {
    "fct_order_items": ("order_item_key", ["order_id", "order_item_id"]),
    "fct_payments": ("payment_key", ["order_id", "payment_sequential"]),
    "fct_orders": ("order_key", ["order_id"]),
}


@pytest.fixture(scope="module")
def nodes():
    return manifest("dev")["nodes"]


@pytest.mark.parametrize(("model", "key"), [(model, key) for model, (key, _) in FACTS.items()])
def test_each_fact_merges_on_its_key(nodes, model, key):
    config = nodes[f"model.analytics_platform.{model}"]["config"]
    assert config["materialized"] == "incremental"
    assert config["incremental_strategy"] == "merge"
    assert config["unique_key"] == key


@pytest.mark.parametrize("model", FACTS)
def test_each_fact_only_rewrites_rows_that_changed(nodes, model):
    node = nodes[f"model.analytics_platform.{model}"]
    assert "row_hash" in node["columns"]
    assert node["config"]["matched_condition"] == "DBT_INTERNAL_SOURCE.row_hash <> DBT_INTERNAL_DEST.row_hash"


@pytest.mark.parametrize("model", FACTS)
def test_each_fact_joins_the_customer_dimension(nodes, model):
    assert "model.analytics_platform.dim_customer" in nodes[f"model.analytics_platform.{model}"]["depends_on"]["nodes"]


def test_every_gold_model_has_an_enforced_contract(nodes):
    gold = [node for node in nodes.values() if node["resource_type"] == "model" and node["schema"].endswith("gold")]
    assert gold
    for node in gold:
        assert node["config"]["contract"]["enforced"], node["name"]
        assert all(column["data_type"] for column in node["columns"].values()), node["name"]
