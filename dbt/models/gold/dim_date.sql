-- 1 row per calendar day. Generated, not loaded: no source sends a calendar.
-- The range is a var so a test, or a longer history, can change it without editing SQL.
with days as (
    select explode(sequence(
        to_date('{{ var("dim_date_start", "2016-01-01") }}'),
        to_date('{{ var("dim_date_end", "2030-12-31") }}'),
        interval 1 day
    )) as date_day
)

select
    date_day,
    cast(year(date_day) as int) as calendar_year,
    cast(quarter(date_day) as int) as calendar_quarter,
    cast(month(date_day) as int) as calendar_month,
    date_format(date_day, 'MMMM') as month_name,
    date_format(date_day, 'yyyy-MM') as calendar_year_month,
    cast(day(date_day) as int) as day_of_month,
    cast(weekday(date_day) + 1 as int) as day_of_week,
    date_format(date_day, 'EEEE') as day_name,
    cast(weekofyear(date_day) as int) as iso_week,
    weekday(date_day) >= 5 as is_weekend,
    trunc(date_day, 'MM') as first_day_of_month,
    to_date(date_trunc('week', date_day)) as first_day_of_week
from days
