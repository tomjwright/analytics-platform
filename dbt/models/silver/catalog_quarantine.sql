with all_entities_bad_data as (
    select
        'products' as entity,
        'missing_id' as reason,
        nullif(trim(product_id), '') as entity_id,
        'product_id' as bad_column,
        product_id as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'products') }}
    where nullif(trim(product_id), '') is null

    union all

    select
        'products' as entity,
        'bad_updated_at' as reason,
        nullif(trim(product_id), '') as entity_id,
        'updated_at' as bad_column,
        updated_at as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'products') }}
    where try_to_timestamp(updated_at) is null

    union all

    select
        'products' as entity,
        'bad_number' as reason,
        nullif(trim(product_id), '') as entity_id,
        'product_height_cm' as bad_column,
        product_height_cm as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'products') }}
    where (nullif(trim(product_height_cm), '') is not null and try_cast(product_height_cm as int) is null)

    union all

    select
        'products' as entity,
        'bad_number' as reason,
        nullif(trim(product_id), '') as entity_id,
        'product_length_cm' as bad_column,
        product_length_cm as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'products') }}
    where (nullif(trim(product_length_cm), '') is not null and try_cast(product_length_cm as int) is null)

    union all

    select
        'products' as entity,
        'bad_number' as reason,
        nullif(trim(product_id), '') as entity_id,
        'product_photos_qty' as bad_column,
        product_photos_qty as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'products') }}
    where (nullif(trim(product_photos_qty), '') is not null and try_cast(product_photos_qty as int) is null)

    union all

    select
        'products' as entity,
        'bad_number' as reason,
        nullif(trim(product_id), '') as entity_id,
        'product_weight_g' as bad_column,
        product_weight_g as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'products') }}
    where (nullif(trim(product_weight_g), '') is not null and try_cast(product_weight_g as int) is null)

    union all

    select
        'products' as entity,
        'bad_number' as reason,
        nullif(trim(product_id), '') as entity_id,
        'product_width_cm' as bad_column,
        product_width_cm as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'products') }}
    where (nullif(trim(product_width_cm), '') is not null and try_cast(product_width_cm as int) is null)

    union all

    select
        'products' as entity,
        'bad_number' as reason,
        nullif(trim(product_id), '') as entity_id,
        'product_name_lenght' as bad_column,
        product_name_lenght as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'products') }}
    where (nullif(trim(product_name_lenght), '') is not null and try_cast(product_name_lenght as int) is null)

    union all

    select
        'products' as entity,
        'bad_number' as reason,
        nullif(trim(product_id), '') as entity_id,
        'product_description_lenght' as bad_column,
        product_description_lenght as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'products') }}
    where
        (
            nullif(trim(product_description_lenght), '') is not null
            and try_cast(product_description_lenght as int) is null
        )

    union all

    select
        'sellers' as entity,
        'missing_id' as reason,
        nullif(trim(seller_id), '') as entity_id,
        'seller_id' as bad_column,
        seller_id as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'sellers') }}
    where nullif(trim(seller_id), '') is null

    union all

    select
        'sellers' as entity,
        'bad_zip' as reason,
        nullif(trim(seller_id), '') as entity_id,
        'seller_zip_code_prefix' as bad_column,
        seller_zip_code_prefix as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'sellers') }}
    where
        case
            when trim(seller_zip_code_prefix) rlike '^[0-9]{1,5}$'
                then lpad(trim(seller_zip_code_prefix), 5, '0')
        end is null

    union all

    select
        'sellers' as entity,
        'bad_updated_at' as reason,
        nullif(trim(seller_id), '') as entity_id,
        'updated_at' as bad_column,
        updated_at as bad_value,
        _source_file,
        _ingested_at
    from {{ source('bronze', 'sellers') }}
    where try_to_timestamp(updated_at) is null

)

select
    entity,
    reason,
    entity_id,
    bad_column,
    bad_value,
    _source_file,
    _ingested_at
from all_entities_bad_data
