{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    on_schema_change='fail',
    unique_key='order_item_key'
) }}

-- 1 row per item line of an Order.
-- Steps:
--   1. Read ref('stg_order_items') (on incremental runs, only rows from the last 3 days, as in Silver).
--   2. Join ref('stg_orders') on order_id, to get each item's customer_unique_id and purchase date.
--   3. Join ref('dim_customer') to the version valid on the purchase date:
--        valid_from <= purchase date < valid_to (valid_to null = still current).
--      A purchase before the Customer's first version gets the earliest version.
--   4. order_item_key = surrogate_key(['order_id', 'order_item_id'], 'olist').
-- TODO(#12): replace this placeholder with the model. The columns and their types are in _gold_facts.yml.
select 1 as todo
