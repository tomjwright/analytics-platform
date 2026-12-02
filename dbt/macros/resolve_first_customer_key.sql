{#
    Returns the customer key for a given customer unique id and purchase date.
#}
{% macro resolve_first_customer_key(table_name) -%}

    left join ( 
    select
        customer_unique_id,
        customer_key,
        valid_from
    from {{ ref('dim_customer') }}
    qualify row_number() over (partition by customer_unique_id order by valid_from) = 1
    ) as fv
        on {{ table_name }}.customer_unique_id = fv.customer_unique_id
            and fv.valid_from > to_date({{ table_name }}.order_purchase_timestamp)

{%- endmacro %}
