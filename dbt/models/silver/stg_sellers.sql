with source as (
    select
        seller_id,
        seller_zip_code_prefix,
        seller_city,
        seller_state,
        updated_at,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'sellers') }}
),

cleaned as (
    select
        nullif(trim(seller_id), '') as seller_id,
        case
            when trim(seller_zip_code_prefix) rlike '^[0-9]{1,5}$'
                then lpad(trim(seller_zip_code_prefix), 5, '0')
        end as seller_zip_code_prefix,
        trim(lower(seller_city)) as seller_city,
        trim(upper(seller_state)) as seller_state,
        try_to_timestamp(updated_at) as updated_at,
        _source_file,
        _ingested_at
    from source
),

quarantined as (
    select
        seller_id,
        seller_zip_code_prefix,
        seller_city,
        seller_state,
        updated_at,
        _source_file,
        _ingested_at
    from cleaned
    where
        seller_id is not null
        and seller_zip_code_prefix is not null
        and updated_at is not null
),

deduped as (
    select *
    from quarantined
    qualify
        row_number() over (partition by seller_id order by updated_at desc, _ingested_at desc, _source_file desc) = 1
)

select
    seller_id,
    seller_zip_code_prefix,
    seller_city,
    seller_state,
    updated_at,
    _source_file,
    _ingested_at
from deduped
