-- Each Customer's versions must chain: a closed version ends exactly where the next begins,
-- only the last one is open, and is_current marks exactly that one.
with ordered as (
    select
        customer_unique_id,
        valid_from,
        valid_to,
        is_current,
        lead(valid_from) over (partition by customer_unique_id order by valid_from) as next_valid_from
    from {{ ref('dim_customer') }}
)

select * from ordered
where
    valid_to is distinct from next_valid_from
    or valid_from >= valid_to
    or is_current != (valid_to is null)
