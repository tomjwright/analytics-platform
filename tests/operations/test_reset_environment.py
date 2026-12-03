import pytest

from analytics_platform.ingestion.bronze import FEEDS as BRONZE_FEEDS
from analytics_platform.operations.reset_environment import FEEDS, drop_statements, parse_args, reset

ARGS = [
    "--catalog", "staging",
    "--source-schema", "source_system",
    "--landing-schema", "landing",
    "--bronze-schema", "bronze",
    "--ops-schema", "ops",
    "--silver-schema", "silver",
    "--gold-schema", "gold",
]  # fmt: skip


class FakeSpark:
    def __init__(self):
        self.statements = []

    def sql(self, statement):
        self.statements.append(statement)


@pytest.fixture
def volumes(tmp_path):
    staging = tmp_path / "staging"
    state = staging / "source_system" / "state"
    (state / "cache").mkdir(parents=True)
    (state / "cache" / "olist_orders_dataset.csv").write_text("cached")
    for name in ["state.json", "orders.json", "catalog.json"]:
        (state / name).write_text("{}")
    drop = staging / "landing" / "files" / "customers" / "ingest_date=2017-01-01"
    drop.mkdir(parents=True)
    (drop / "customers_2017-01-01.csv").write_text("rows")
    (staging / "landing" / "files" / "_checkpoints" / "bronze_customers").mkdir(parents=True)
    bookmark = staging / "ops" / "checkpoints" / "bronze_customers" / "checkpoint"
    bookmark.mkdir(parents=True)
    (bookmark / "offsets").write_text("0")
    return tmp_path


def run(volumes, confirm="staging"):
    spark = FakeSpark()
    log = reset(spark, parse_args([*ARGS, "--confirm", confirm]), volumes)
    return spark, log


def test_reset_empties_the_state_the_landing_files_and_the_bookmarks(volumes):
    run(volumes)
    staging = volumes / "staging"
    assert [p.name for p in (staging / "source_system" / "state").iterdir()] == ["cache"]
    assert list((staging / "landing" / "files").iterdir()) == []
    assert list((staging / "ops" / "checkpoints").iterdir()) == []


def test_reset_keeps_the_olist_cache_so_the_replay_does_not_download_it_again(volumes):
    run(volumes)
    cached = volumes / "staging" / "source_system" / "state" / "cache" / "olist_orders_dataset.csv"
    assert cached.read_text() == "cached"


def test_reset_drops_every_bronze_table_then_silver_and_gold(volumes):
    spark, log = run(volumes)
    assert spark.statements == log["statements"] == drop_statements("staging", "bronze", "ops", "silver", "gold")
    assert spark.statements[-2:] == [
        "DROP SCHEMA IF EXISTS staging.silver CASCADE",
        "DROP SCHEMA IF EXISTS staging.gold CASCADE",
    ]
    assert "DROP TABLE IF EXISTS staging.bronze.order_items" in spark.statements


def test_reset_forgets_the_gold_versions_so_a_rollback_cannot_restore_a_pre_reset_snapshot(volumes):
    spark, _ = run(volumes)
    assert "DROP TABLE IF EXISTS staging.ops.gold_versions" in spark.statements


def test_reset_covers_every_bronze_feed():
    assert set(FEEDS) == set(BRONZE_FEEDS)


def test_a_confirmation_that_is_not_the_catalog_changes_nothing(volumes):
    with pytest.raises(ValueError, match="must repeat the catalog"):
        run(volumes, confirm="prod")
    assert (volumes / "staging" / "source_system" / "state" / "state.json").exists()


def test_a_new_environment_with_nothing_to_delete_still_resets(tmp_path):
    spark, log = run(tmp_path)
    assert log["deleted"] == []
    assert len(spark.statements) == len(FEEDS) + 3


def test_reset_logs_what_it_deleted(volumes):
    _, log = run(volumes)
    assert (log["event"], log["catalog"]) == ("environment_reset", "staging")
    deleted = [path.split("/staging/", 1)[1] for path in log["deleted"]]
    assert deleted == [
        "source_system/state/catalog.json",
        "source_system/state/orders.json",
        "source_system/state/state.json",
        "landing/files/_checkpoints",
        "landing/files/customers",
        "ops/checkpoints/bronze_customers",
    ]


@pytest.mark.parametrize("flag", [*ARGS[::2], "--confirm"])
def test_every_argument_is_required(flag):
    args = [*ARGS, "--confirm", "staging"]
    position = args.index(flag)
    with pytest.raises(SystemExit):
        parse_args(args[:position] + args[position + 2 :])
