-- TODO(ticket 07): every distinct version of every Customer, from Bronze's full history.
-- dim_customer builds SCD Type 2 from this, so history is a pure function of Bronze:
-- drop Gold and rebuild it, and you get the same rows and keys.
-- 1. Move the `cleaned` and `remove_errors` CTEs here from stg_customers, unchanged.
-- 2. One row per Customer per updated_at: the same day can arrive in two File Drops.
--    Keep the latest _ingested_at, then the greatest _source_file (stg_customers' tie-breaks).
-- 3. Drop a version whose zip_code_prefix, city and state all equal the Customer's previous
--    version: a re-sent row is not a move. lag() over the Customer's versions gives "previous".
--    Careful: a Customer who moves A -> B -> A has 3 versions, not 2.
-- Keep the columns stg_customers has: customer_unique_id, zip_code_prefix, city, state,
-- updated_at, _ingested_at, _source_file.
select
    customer_unique_id,
    zip_code_prefix,
    city,
    state,
    updated_at,
    _ingested_at,
    _source_file
from {{ source('bronze', 'customers') }}
