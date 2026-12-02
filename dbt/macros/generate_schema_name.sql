{#
    Decides the schema each model is built in. dbt's default glues the target schema
    and the model's +schema together everywhere, e.g. `default_silver` in prod.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}

    {%- set default_schema = target.schema -%}
    {%- if custom_schema_name is none -%}

        {{ default_schema }}

{%- elif target.name in ('dev', 'ci') -%}

        {{ default_schema }}_{{ custom_schema_name | trim }}

{%- else -%}

        {{ custom_schema_name | trim }}
        
    {%- endif -%}
{%- endmacro %}
