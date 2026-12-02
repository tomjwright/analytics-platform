{{ config(materialized='incremental', incremental_strategy='merge', unique_key=['order_id', 'order_item_id']) }}

with bronze as (
    select *
    from {{ source('bronze', 'order_items') }}

    {% if is_incremental() %}        -- false on the first run, true on every run after
        where _ingested_at >= (
            select coalesce(max(current_order_items._ingested_at), timestamp '1900-01-01') - interval 3 days
            from {{ this }} as current_order_items
        )
    {% endif %}

),

cleaned as (
    select
        trim(order_id) as order_id,
        try_cast(order_item_id as integer) as order_item_id,
        trim(product_id) as product_id,
        trim(seller_id) as seller_id,
        try_to_timestamp(shipping_limit_date) as shipping_limit_date,
        try_cast(price as decimal(10, 2)) as price,
        try_cast(freight_value as decimal(10, 2)) as freight_value,
        try_to_timestamp(updated_at) as updated_at,
        _source_file,
        _ingested_at
    from bronze
),

vaild as (
    select
        order_id,
        order_item_id,
        product_id,
        seller_id,
        shipping_limit_date,
        price,
        freight_value,
        updated_at,
        _source_file,
        _ingested_at
    from cleaned
    where
        nullif(order_id, '') is not null
        and updated_at is not null
        and order_item_id is not null
        and price is not null
),

candidates as (
    select
        order_id,
        order_item_id,
        product_id,
        seller_id,
        shipping_limit_date,
        price,
        freight_value,
        updated_at,
        _source_file,
        _ingested_at
    from vaild
    {% if is_incremental() %}
        union all
        select
            order_id,
            order_item_id,
            product_id,
            seller_id,
            shipping_limit_date,
            price,
            freight_value,
            updated_at,
            _source_file,
            _ingested_at
        from {{ this }} as current_order_items
        where
            (current_order_items.order_id, current_order_items.order_item_id) in (select
                v.order_id,
                v.order_item_id
            from vaild as v)
    {% endif %}
),

final as (
    select
        order_id,
        order_item_id,
        product_id,
        seller_id,
        shipping_limit_date,
        price,
        freight_value,
        updated_at,
        _source_file,
        _ingested_at
    from candidates
    qualify
        row_number()
            over (partition by order_id, order_item_id order by updated_at desc, _ingested_at desc, _source_file desc)
        = 1
)

select
    order_id,
    order_item_id,
    product_id,
    seller_id,
    shipping_limit_date,
    price,
    freight_value,
    updated_at,
    _source_file,
    _ingested_at
from final
