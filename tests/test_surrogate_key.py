"""Ticket 07: the surrogate_key macro, rendered with plain Jinja and run on local Spark.

Spark SQL and Databricks SQL share sha2, to_json and cast, so a key computed here is the key
Databricks computes. Needs Java, like the Bronze tests.
"""

import re
from pathlib import Path

import jinja2
import pytest

MACRO = Path(__file__).resolve().parent.parent / "dbt" / "macros" / "surrogate_key.sql"


def surrogate_key_sql(columns, source_system):
    module = jinja2.Environment(autoescape=False).from_string(MACRO.read_text()).module  # noqa: S701 (SQL, not HTML)
    return str(module.surrogate_key(columns, source_system)).strip()


def key(spark, *values, source_system="olist"):
    names = [f"c{i}" for i in range(len(values))]
    frame = spark.createDataFrame([values], ", ".join(f"{name} string" for name in names))
    return frame.selectExpr(f"{surrogate_key_sql(names, source_system)} as k").first()["k"]


def test_the_key_is_a_sha256_hex_string(spark):
    assert re.fullmatch(r"[0-9a-f]{64}", key(spark, "u1", "2017-01-05"))


def test_the_same_inputs_give_the_same_key(spark):
    assert key(spark, "u1", "2017-01-05") == key(spark, "u1", "2017-01-05")


def test_a_different_value_gives_a_different_key(spark):
    assert key(spark, "u1", "2017-01-05") != key(spark, "u1", "2017-01-06")


def test_null_and_empty_string_differ(spark):
    assert key(spark, None, "x") != key(spark, "", "x")


@pytest.mark.parametrize("sentinel", ["<null>", "null", "NULL", "\\N", "_dbt_utils_surrogate_key_null_"])
def test_null_never_collides_with_a_sentinel_string(spark, sentinel):
    assert key(spark, None, "x") != key(spark, sentinel, "x")


@pytest.mark.parametrize("delimiter", ["|", "||", "-", ",", "~", ":"])
def test_a_delimiter_inside_a_value_never_collides(spark, delimiter):
    assert key(spark, f"a{delimiter}b", "c") != key(spark, "a", f"b{delimiter}c")


def test_column_boundaries_matter(spark):
    assert key(spark, "ab", "c") != key(spark, "a", "bc")


def test_a_trailing_null_column_still_changes_the_key(spark):
    assert key(spark, "a") != key(spark, "a", None)


def test_the_source_system_is_part_of_the_key(spark):
    assert key(spark, "u1", source_system="olist") != key(spark, "u1", source_system="crm")
