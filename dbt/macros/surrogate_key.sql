-- SHA-256 of to_json over the cast columns, so nulls and delimiters can't collide.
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
