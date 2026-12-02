-- Every distinct address version per Customer, rebuilt from Bronze.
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

compare_versions as (
    select
        *,
        lag(city, 1) over (partition by customer_unique_id order by updated_at asc, _ingested_at asc) as previous_city,
        lag(state, 1)
            over (partition by customer_unique_id order by updated_at asc, _ingested_at asc)
            as previous_state,
        lag(zip_code_prefix, 1)
            over (partition by customer_unique_id order by updated_at asc, _ingested_at asc)
            as previous_zip_code_prefix
    from remove_errors
),

filtered as (
    select *
    from compare_versions
    where
        previous_zip_code_prefix is distinct from zip_code_prefix
        or previous_city is distinct from city
        or previous_state is distinct from state
)

final as (
    select * from filtered
    qualify row_number() over (
        partition by customer_unique_id, updated_at
        order by _ingested_at desc, _source_file desc
    ) = 1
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
