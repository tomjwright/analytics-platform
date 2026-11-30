-- Select latest row from stg_customer_versions

select * from {{ ref('stg_customer_versions') }}
qualify row_number() over (
    partition by customer_unique_id
    order by updated_at desc, _ingested_at desc, _source_file desc
) = 1
