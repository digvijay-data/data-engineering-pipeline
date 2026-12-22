-- The daily mart and the trip view must agree.
with daily as (select city, trip_month, sum(trips) as n from {{ ref('mart_daily_city') }} group by 1, 2),
facts as (
    select city, trip_month, sum(valid_trips - false_starts) as n from {{ ref('mart_data_quality') }}
    where trip_month >= date '2025-01-01' group by 1, 2
)
select f.city, f.trip_month, f.n as fact_trips, d.n as daily_trips
from facts as f left join daily as d on d.city = f.city and d.trip_month = f.trip_month
where coalesce(d.n, -1) <> f.n
