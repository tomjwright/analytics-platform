{#
    Returns the reprocess filter for a given table name and columns.
#}
{% macro reprocess_filter(table_name, columns) -%}

    where
        greatest({{ table_name }}._ingested_at, orders._ingested_at)
        >= (
            select coalesce(max(max_ingested_at._ingested_at), timestamp '1900-01-01') - interval 3 days
            from {{ this }} as max_ingested_at
        )
        or (
        {% for column in columns %}
        {{ table_name }}.{{ column }}{% if not loop.last %}, {% endif %}
    {% endfor %}
        ) in (
            select
                {% for column in columns %}
                    current_data.{{ column }}{% if not loop.last %}, {% endif %}
    {% endfor %}
            from {{ this }} as current_data
            where current_data.customer_key is null
        )
        or orders.customer_unique_id in (
            select new_versions.customer_unique_id
            from {{ ref('dim_customer') }} as new_versions
            where new_versions._ingested_at >= (
                select coalesce(max(current_customer._ingested_at), timestamp '1900-01-01') - interval 3 days
                from {{ this }} as current_customer
            )
        )

{%- endmacro %}
