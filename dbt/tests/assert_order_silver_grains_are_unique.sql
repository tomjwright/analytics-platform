-- Silver keeps 1 row per grain; any row returned here is a duplicate.
select
    'stg_order_items' as model_name,
    order_id,
    cast(order_item_id as string) as grain_value
from {{ ref('stg_order_items') }}
group by order_id, order_item_id
having count(*) > 1
union all
select
    'stg_payments' as model_name,
    order_id,
    cast(payment_sequential as string) as grain_value
from {{ ref('stg_payments') }}
group by order_id, payment_sequential
having count(*) > 1
