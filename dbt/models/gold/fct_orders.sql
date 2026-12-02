{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    on_schema_change='fail',
    unique_key='order_key'
) }}

-- Accumulating snapshot: 1 row per Order, updated in place as each milestone happens.
-- Steps:
--   1. Read ref('stg_orders'): it already holds each Order's latest status and milestone times.
--   2. Rename the milestones: purchased_at, approved_at, shipped_at (delivered to the carrier),
--      delivered_at, estimated_delivery_at.
--   3. days_to_deliver = whole days from purchased_at to delivered_at (null until delivered).
--      delivered_late = delivered_at > estimated_delivery_at (null until delivered).
--   4. customer_key: the dim_customer version valid on the purchase date, as in fct_order_items.
--   5. order_key = surrogate_key(['order_id'], 'olist').
-- TODO(#12): replace this placeholder with the model. The columns and their types are in _gold_facts.yml.
select 1 as todo
