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
with cleaned as (
    select
        trim(customer_unique_id) as customer_unique_id,
        case
            when trim(zip_code_prefix) rlike '^[0-9]{1,5}$'
                then lpad(trim(zip_code_prefix), 5, '0')
        end as zip_code_prefix,
        trim(lower(city)) as city,
        trim(upper(state)) as state,
        try_to_date(updated_at) as updated_at,
        _ingested_at,
        trim(_source_file) as _source_file
    from {{ source('bronze', 'customers') }}
),

remove_errors as (
    select * from cleaned
    where
        updated_at is not null
        and nullif(customer_unique_id, '') is not null
        and zip_code_prefix is not null
),

deduped as (
    select * from remove_errors
    qualify row_number() over (
        partition by customer_unique_id, updated_at
        order by _ingested_at desc, _source_file desc
    ) = 1
),

previous_versions as (
    select
        *,
        lag(named_struct(
            'zip_code_prefix', zip_code_prefix,
            'city', city,
            'state', state
        )) over (partition by customer_unique_id order by updated_at asc, _ingested_at asc) as previous_version
    from deduped
),

final as (
    select *
    from previous_versions
    where
        previous_version.zip_code_prefix is distinct from previous_versions.zip_code_prefix
        or previous_version.city is distinct from previous_versions.city
        or previous_version.state is distinct from previous_versions.state
)

select
    customer_unique_id,
    zip_code_prefix,
    city,
    state,
    updated_at,
    _ingested_at,
    _source_file
from final
