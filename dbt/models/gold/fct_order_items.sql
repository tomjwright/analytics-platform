{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    matched_condition='DBT_INTERNAL_SOURCE.row_hash <> DBT_INTERNAL_DEST.row_hash',
    on_schema_change='fail',
    unique_key='order_item_key'
) }}

with order_items_cte as (
    select
        order_items.order_id,
        order_items.order_item_id,
        coalesce(customer.customer_key, fv.customer_key) as customer_key,
        order_items.product_id,
        order_items.seller_id,
        try_cast(orders.order_purchase_timestamp as date) as order_purchase_date,
        order_items.price,
        order_items.freight_value,
        order_items._ingested_at
    from {{ ref('stg_order_items') }} as order_items
    left join {{ ref('stg_orders') }} as orders on order_items.order_id = orders.order_id
    {{ valid_customer_record('orders') }}
    {{ resolve_first_customer_key('orders') }}

    {% if is_incremental() %}
        {{ reprocess_filter('order_items', ['order_id', 'order_item_id']) }}
    {% endif %}

)

select
    {{ surrogate_key(['order_id', 'order_item_id'], 'olist') }} as order_item_key,
    *,
    {{ surrogate_key([
        'order_id',
        'order_item_id',
        'customer_key',
        'product_id',
        'seller_id',
        'order_purchase_date',
        'price',
        'freight_value'
    ], 'olist') }} as row_hash
from order_items_cte
