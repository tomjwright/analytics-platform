-- TODO(ticket 07): a surrogate key: the same inputs always give the same key, in every
-- environment, and two different inputs never do.
-- surrogate_key(['customer_unique_id', 'valid_from'], 'olist') returns a SQL expression:
-- a 64-character sha256 hex string of source_system plus every column.
-- Decide before you write it (tests/test_surrogate_key.py checks each one):
-- - Null: concat_ws skips nulls, and coalesce(col, '<null>') makes a real '<null>' collide.
--   dbt_utils.generate_surrogate_key has exactly that collision.
-- - Delimiters: with '|', ('a|b', 'c') and ('a', 'b|c') join to the same text.
-- - Types: cast every column to string, so a date and its text form hash the same everywhere.
-- Hint: to_json(array(...)) encodes nulls, quotes and boundaries for you; sha2(text, 256) hashes it.
-- Plain Jinja only (no adapter or dbt context): the Python tests render this file directly.
{% macro surrogate_key(columns, source_system) -%}
    sha2(
        to_json(
            array('{{ source_system }}'
            {% for column in columns %}, cast({{ column }} as string)
            {% endfor %})
        ),
        256
    )
{%- endmacro %}
