{{ config(materialized='incremental', incremental_strategy='merge', unique_key='order_id') }}

with bronze as (
    select *
    from {{ source('bronze', 'orders') }}

    {% if is_incremental() %}        -- false on the first run, true on every run after
        where _ingested_at >= (
            select coalesce(max(current_orders._ingested_at), timestamp '1900-01-01') - interval 3 days
            from {{ this }} as current_orders
        )
    {% endif %}

),

cleaned as (
    select
        trim(order_id) as order_id,
        trim(customer_unique_id) as customer_unique_id,
        trim(order_status) as order_status,
        try_to_timestamp(order_purchase_timestamp) as order_purchase_timestamp,
        try_to_timestamp(order_approved_at) as order_approved_at,
        try_to_timestamp(order_delivered_carrier_date) as order_delivered_carrier_date,
        try_to_timestamp(order_delivered_customer_date) as order_delivered_customer_date,
        try_to_timestamp(order_estimated_delivery_date) as order_estimated_delivery_date,
        try_to_timestamp(updated_at) as updated_at,
        _source_file,
        _ingested_at
    from bronze
),

vaild as (
    select
        order_id,
        customer_unique_id,
        order_status,
        order_purchase_timestamp,
        order_approved_at,
        order_delivered_carrier_date,
        order_delivered_customer_date,
        order_estimated_delivery_date,
        updated_at,
        _source_file,
        _ingested_at
    from cleaned
    where
        nullif(order_id, '') is not null
        and updated_at is not null
),

candidates as (
    select
        order_id,
        customer_unique_id,
        order_status,
        order_purchase_timestamp,
        order_approved_at,
        order_delivered_carrier_date,
        order_delivered_customer_date,
        order_estimated_delivery_date,
        updated_at,
        _source_file,
        _ingested_at
    from vaild
    {% if is_incremental() %}
        union all
        select
            order_id,
            customer_unique_id,
            order_status,
            order_purchase_timestamp,
            order_approved_at,
            order_delivered_carrier_date,
            order_delivered_customer_date,
            order_estimated_delivery_date,
            updated_at,
            _source_file,
            _ingested_at
        from {{ this }} as current_orders
        where current_orders.order_id in (select v.order_id from vaild as v)
    {% endif %}
),

final as (
    select
        order_id,
        customer_unique_id,
        order_status,
        order_purchase_timestamp,
        order_approved_at,
        order_delivered_carrier_date,
        order_delivered_customer_date,
        order_estimated_delivery_date,
        updated_at,
        _ingested_at,
        _source_file
    from candidates
    qualify row_number() over (partition by order_id order by updated_at desc, _ingested_at desc, _source_file desc) = 1
)

select
    order_id,
    customer_unique_id,
    order_status,
    order_purchase_timestamp,
    order_approved_at,
    order_delivered_carrier_date,
    order_delivered_customer_date,
    order_estimated_delivery_date,
    updated_at,
    _ingested_at,
    _source_file
from final
