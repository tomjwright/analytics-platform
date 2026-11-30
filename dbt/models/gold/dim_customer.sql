-- TODO(ticket 07): SCD Type 2 Customer dimension: one row per version of each Customer.
-- Source: ref('stg_customer_versions'), not stg_customers (that one keeps only the latest).
-- - customer_key: surrogate_key(['customer_unique_id', 'valid_from'], 'olist') in double curly braces. Why must
--   valid_from be in the key?
-- - customer_unique_id, zip_code_prefix, city, state.
-- - valid_from: the version's updated_at.
-- - valid_to: the next version's valid_from (lead() over the Customer's versions), null for the
--   current version. Half-open [valid_from, valid_to): no gap, no overlap.
-- - is_current: valid_to is null.
-- Analysts join facts with: order_date >= valid_from and (order_date < valid_to or valid_to is null).
with history as (
    select
        customer_unique_id,
        zip_code_prefix,
        city,
        state,
        updated_at as valid_from,
        lead(updated_at) over (partition by customer_unique_id order by updated_at asc) as valid_to
    from {{ ref('stg_customer_versions') }}
)

select
    {{ surrogate_key(['customer_unique_id', 'valid_from'], 'olist') }} as customer_key,
    customer_unique_id,
    zip_code_prefix,
    city,
    state,
    valid_from,
    valid_to,
    valid_to is null as is_current
from history
