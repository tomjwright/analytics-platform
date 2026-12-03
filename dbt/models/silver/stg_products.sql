with source as (
    select
        product_id,
        product_category_name,
        product_name_lenght,
        product_description_lenght,
        product_photos_qty,
        product_weight_g,
        product_length_cm,
        product_height_cm,
        product_width_cm,
        updated_at,
        _source_file,
        _ingested_at
    from
        {{ source('bronze', 'products') }}
),

validated as (
    select
        product_id,
        product_category_name,
        product_name_lenght,
        product_description_lenght,
        product_photos_qty,
        product_weight_g,
        product_length_cm,
        product_height_cm,
        product_width_cm,
        updated_at,
        _source_file,
        _ingested_at
    from source
    where
        nullif(trim(product_id), '') is not null
        and try_to_timestamp(updated_at) is not null
        and (nullif(trim(product_length_cm), '') is null or try_cast(product_length_cm as int) is not null)
        and (nullif(trim(product_height_cm), '') is null or try_cast(product_height_cm as int) is not null)
        and (nullif(trim(product_width_cm), '') is null or try_cast(product_width_cm as int) is not null)
        and (nullif(trim(product_weight_g), '') is null or try_cast(product_weight_g as int) is not null)
        and (nullif(trim(product_name_lenght), '') is null or try_cast(product_name_lenght as int) is not null)
        and (
            nullif(trim(product_description_lenght), '') is null
            or try_cast(product_description_lenght as int) is not null
        )
        and (nullif(trim(product_photos_qty), '') is null or try_cast(product_photos_qty as int) is not null)
),

cleaned as (
    select
        nullif(trim(product_id), '') as product_id,
        nullif(trim(lower(product_category_name)), '') as product_category_name,
        try_cast(product_name_lenght as int) as product_name_length,
        try_cast(product_description_lenght as int) as product_description_length,
        try_cast(product_photos_qty as int) as product_photos_qty,
        try_cast(product_weight_g as int) as product_weight_g,
        try_cast(product_length_cm as int) as product_length_cm,
        try_cast(product_height_cm as int) as product_height_cm,
        try_cast(product_width_cm as int) as product_width_cm,
        try_to_timestamp(updated_at) as updated_at,
        _source_file,
        _ingested_at
    from validated
),

deduped as (
    select *
    from cleaned
    qualify
        row_number() over (partition by product_id order by updated_at desc, _ingested_at desc, _source_file desc) = 1
)

select
    product_id,
    product_category_name,
    product_name_length,
    product_description_length,
    product_photos_qty,
    product_weight_g,
    product_length_cm,
    product_height_cm,
    product_width_cm,
    updated_at,
    _source_file,
    _ingested_at
from deduped
