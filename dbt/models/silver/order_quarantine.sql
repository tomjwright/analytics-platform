with all_entities_bad_data as (
    select
        'orders' as entity,
        'missing_order_id' as reason,
        order_id,
        updated_at,
        null as bad_price,
        null as bad_payment_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'orders') }}
    where nullif(trim(order_id), '') is null

    union all

    select
        'orders' as entity,
        'bad_updated_at' as reason,
        order_id,
        updated_at,
        null as bad_price,
        null as bad_payment_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'orders') }}
    where try_to_timestamp(updated_at) is null

    union all

    select
        'order_items' as entity,
        'missing_order_id' as reason,
        order_id,
        updated_at,
        price as bad_price,
        null as bad_payment_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'order_items') }}
    where nullif(trim(order_id), '') is null

    union all

    select
        'order_items' as entity,
        'bad_updated_at' as reason,
        order_id,
        updated_at,
        price as bad_price,
        null as bad_payment_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'order_items') }}
    where try_to_timestamp(updated_at) is null

    union all

    select
        'order_items' as entity,
        'bad_price' as reason,
        order_id,
        updated_at,
        price as bad_price,
        null as bad_payment_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'order_items') }}
    where try_cast(price as decimal(10, 2)) is null

    union all

    select
        'payments' as entity,
        'missing_order_id' as reason,
        order_id,
        updated_at,
        null as bad_price,
        payment_value as bad_payment_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'payments') }}
    where nullif(trim(order_id), '') is null

    union all

    select
        'payments' as entity,
        'bad_payment_value' as reason,
        order_id,
        updated_at,
        null as bad_price,
        payment_value as bad_payment_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'payments') }}
    where try_cast(coalesce(payment_value, _rescued_data:payment_amount) as decimal(10, 2)) is null

    union all

    select
        'payments' as entity,
        'bad_updated_at' as reason,
        order_id,
        updated_at,
        null as bad_price,
        payment_value as bad_payment_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'payments') }}
    where try_to_timestamp(updated_at) is null

),

missing_order_for_order_item as (
    select
        'order_items' as entity,
        'missing_order' as reason,
        order_items.order_id,
        order_items.updated_at,
        order_items.price as bad_price,
        null as bad_payment_value,
        order_items._source_file,
        order_items._ingested_at
    from {{ source('bronze', 'order_items') }} as order_items
    left join {{ ref('stg_orders') }} as orders on order_items.order_id = orders.order_id
    where nullif(trim(order_items.order_id), '') is not null and trim(orders.order_id) is null
),

missing_order_for_payment as (
    select
        'payments' as entity,
        'missing_order' as reason,
        payments.order_id,
        payments.updated_at,
        null as bad_price,
        payments.payment_value as bad_payment_value,
        payments._source_file,
        payments._ingested_at
    from {{ source('bronze', 'payments') }} as payments
    left join {{ ref('stg_orders') }} as orders on payments.order_id = orders.order_id
    where nullif(trim(payments.order_id), '') is not null and trim(orders.order_id) is null
)

select
    entity,
    reason,
    order_id,
    _source_file,
    _ingested_at
from all_entities_bad_data

union all

select
    entity,
    reason,
    order_id,
    _source_file,
    _ingested_at
from missing_order_for_order_item

union all

select
    entity,
    reason,
    order_id,
    _source_file,
    _ingested_at
from missing_order_for_payment
