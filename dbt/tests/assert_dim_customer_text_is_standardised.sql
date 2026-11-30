-- Gold serves Silver's standardised text. The rollback drill shipped upper-case cities through
-- every check; this test fails on that change.
select
    customer_key,
    city,
    state,
    zip_code_prefix
from {{ ref('dim_customer') }}
where
    city != lower(trim(city))
    or state != upper(trim(state))
    or not zip_code_prefix rlike '^[0-9]{5}$'
