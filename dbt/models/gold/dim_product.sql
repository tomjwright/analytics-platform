select
    silver.product_id,
    silver.product_category_name,
    coalesce(seed.product_category_name_english, silver.product_category_name) as product_category_name_english,
    silver.product_name_length,
    silver.product_description_length,
    silver.product_photos_qty,
    silver.product_weight_g,
    silver.product_length_cm,
    silver.product_height_cm,
    silver.product_width_cm,
    silver.updated_at
from {{ ref('stg_products') }} as silver
left join {{ ref('product_category_name_translation') }} as seed
    on silver.product_category_name = seed.product_category_name
