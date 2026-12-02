{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    matched_condition='DBT_INTERNAL_SOURCE.row_hash <> DBT_INTERNAL_DEST.row_hash',
    on_schema_change='fail',
    unique_key='payment_key'
) }}


with payments_data as (
    select
        payments.order_id,
        payments.payment_sequential,
        coalesce(customer.customer_key, fv.customer_key) as customer_key,
        try_cast(orders.order_purchase_timestamp as date) as order_purchase_date,
        payments.payment_type,
        payments.payment_installments,
        payments.payment_value,
        payments._ingested_at
    from {{ ref('stg_payments') }} as payments
    left join {{ ref('stg_orders') }} as orders on payments.order_id = orders.order_id
    {{ valid_customer_record('orders') }}
    {{ resolve_first_customer_key('orders') }}

    {% if is_incremental() %}
        {{ reprocess_filter('payments', ['order_id', 'payment_sequential']) }}
    {% endif %}
)

select
    {{ surrogate_key(['order_id', 'payment_sequential'], 'olist') }} as payment_key,
    *,
    {{ surrogate_key([
        'order_id',
        'payment_sequential',
        'customer_key',
        'order_purchase_date',
        'payment_type',
        'payment_installments',
        'payment_value'
    ], 'olist') }} as row_hash
from payments_data
