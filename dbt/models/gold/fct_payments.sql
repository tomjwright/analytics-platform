{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    on_schema_change='fail',
    unique_key='payment_key'
) }}

-- 1 row per payment of an Order.
-- Same steps as fct_order_items, from ref('stg_payments'),
-- with payment_key = surrogate_key(['order_id', 'payment_sequential'], 'olist').
-- TODO(#12): replace this placeholder with the model. The columns and their types are in _gold_facts.yml.
select 1 as todo
