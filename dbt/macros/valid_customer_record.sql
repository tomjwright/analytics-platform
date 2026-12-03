{#
    Returns the join condition for returning the customer dimension record valid on the purchase date.
#}
{% macro valid_customer_record(table_name) -%}

    left join {{ ref('dim_customer') }} as customer
    --return the customer version valid on the purchase date
        on
            {{ table_name }}.customer_unique_id = customer.customer_unique_id
            and to_date({{ table_name }}.order_purchase_timestamp) >= customer.valid_from
            and (to_date({{ table_name }}.order_purchase_timestamp) < customer.valid_to or customer.valid_to is null)

{%- endmacro %}