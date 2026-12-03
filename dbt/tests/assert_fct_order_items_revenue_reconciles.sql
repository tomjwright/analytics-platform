-- Gold must hold every Silver item exactly once: a join that drops or duplicates items changes
-- the row count or the totals. Silver, not the published Olist totals, is the reference, because
-- the warehouse only holds the files delivered so far. Any row returned here is a mismatch.
with gold as (
    select
        count(*) as item_count,
        sum(price) as total_price,
        sum(freight_value) as total_freight
    from {{ ref('fct_order_items') }}
),

silver as (
    select
        count(*) as item_count,
        sum(price) as total_price,
        sum(freight_value) as total_freight
    from {{ ref('stg_order_items') }}
)

select
    gold.item_count as gold_item_count,
    silver.item_count as silver_item_count,
    gold.total_price as gold_total_price,
    silver.total_price as silver_total_price,
    gold.total_freight as gold_total_freight,
    silver.total_freight as silver_total_freight
from gold
cross join silver
where
    gold.item_count <> silver.item_count
    or gold.total_price is distinct from silver.total_price
    or gold.total_freight is distinct from silver.total_freight
