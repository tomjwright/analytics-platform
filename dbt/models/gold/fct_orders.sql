{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    matched_condition='DBT_INTERNAL_SOURCE.row_hash <> DBT_INTERNAL_DEST.row_hash',
    on_schema_change='fail',
    unique_key='order_key'
) }}

with orders_data as (
    select
        orders.order_id,
        coalesce(customer.customer_key, fv.customer_key) as customer_key,
        orders.order_status,
        orders.order_purchase_timestamp as purchased_at,
        orders.order_approved_at as approved_at,
        orders.order_delivered_carrier_date as shipped_at,
        orders.order_delivered_customer_date as delivered_at,
        orders.order_estimated_delivery_date as estimated_delivery_at,
        cast(
            datediff(day, orders.order_purchase_timestamp, orders.order_delivered_customer_date) as int
        ) as days_to_deliver,
        to_date(orders.order_delivered_customer_date) 
        > to_date(orders.order_estimated_delivery_date) as delivered_late,
        orders.updated_at,
        orders._ingested_at
    from {{ ref('stg_orders') }} as orders
    {{ valid_customer_record('orders') }}
    {{ resolve_first_customer_key('orders') }}

    {% if is_incremental() %}
        {{ reprocess_filter('orders', ['order_id']) }}
    {% endif %}

)

select
    {{ surrogate_key(['order_id'], 'olist') }} as order_key,
    *,
    {{ surrogate_key([
        'order_id',
        'customer_key',
        'order_status',
        'purchased_at',
        'approved_at',
        'shipped_at',
        'delivered_at',
        'estimated_delivery_at',
        'days_to_deliver',
        'delivered_late',
        'updated_at'
    ], 'olist') }} as row_hash
from orders_data
