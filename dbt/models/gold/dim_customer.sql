-- SCD2, with half-open [valid_from, valid_to) intervals.  
with history as (
    select
        customer_unique_id,
        zip_code_prefix,
        city,
        state,
        updated_at as valid_from,
        lead(updated_at) over (partition by customer_unique_id order by updated_at asc) as valid_to,
        _ingested_at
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
    valid_to is null as is_current,
    _ingested_at
from history
