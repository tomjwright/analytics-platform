{{ config(materialized='incremental', incremental_strategy='merge', unique_key=['order_id', 'payment_sequential']) }}

with bronze as (
    select *
    from {{ source('bronze', 'payments') }}

    {% if is_incremental() %}        -- false on the first run, true on every run after
        where _ingested_at >= (
            select coalesce(max(current_payments._ingested_at), timestamp '1900-01-01') - interval 3 days
            from {{ this }} as current_payments
        )
    {% endif %}

),

cleaned as (
    select
        trim(order_id) as order_id,
        try_cast(payment_sequential as integer) as payment_sequential,
        trim(payment_type) as payment_type,
        try_cast(payment_installments as integer) as payment_installments,
        try_cast(coalesce(payment_value, _rescued_data:payment_amount) as decimal(10, 2)) as payment_value,
        try_to_timestamp(updated_at) as updated_at,
        _source_file,
        _ingested_at
    from bronze
),

vaild as (
    select
        order_id,
        payment_sequential,
        payment_type,
        payment_installments,
        payment_value,
        updated_at,
        _source_file,
        _ingested_at
    from cleaned
    where
        nullif(order_id, '') is not null
        and updated_at is not null
        and payment_sequential is not null
        and payment_value is not null
),

candidates as (
    select
        order_id,
        payment_sequential,
        payment_type,
        payment_installments,
        payment_value,
        updated_at,
        _source_file,
        _ingested_at
    from vaild
    {% if is_incremental() %}
        union all
        select
            order_id,
            payment_sequential,
            payment_type,
            payment_installments,
            payment_value,
            updated_at,
            _source_file,
            _ingested_at
        from {{ this }} as current_payment_items
        where
            (current_payment_items.order_id, current_payment_items.payment_sequential) in (select
                v.order_id,
                v.payment_sequential
            from vaild as v)
    {% endif %}
),

final as (
    select
        order_id,
        payment_sequential,
        payment_type,
        payment_installments,
        payment_value,
        updated_at,
        _source_file,
        _ingested_at
    from candidates
    qualify
        row_number()
            over (
                partition by order_id, payment_sequential order by updated_at desc, _ingested_at desc, _source_file desc
            )
        = 1
)

select
    order_id,
    payment_sequential,
    payment_type,
    payment_installments,
    payment_value,
    updated_at,
    _source_file,
    _ingested_at
from final
