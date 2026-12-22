-- Stations opened and closed per month, counted twice: on raw ids and after id matching.
-- The gap between the two is what a dashboard built directly on the files would get wrong.
with by_id as (

    select city, station_id as station, min(trip_month) as first_month, max(trip_month) as last_month
    from {{ ref('int_station_months') }}
    group by 1, 2

),

by_station as (

    select city, station_id as station, first_month, last_month from {{ ref('dim_station') }}

),

events as (

    select city, first_month as trip_month, 1 as raw_opened, 0 as raw_closed, 0 as opened, 0 as closed from by_id
    union all
    select city, {{ add_months('last_month', 1) }}, 0, 1, 0, 0 from by_id
    union all
    select city, first_month, 0, 0, 1, 0 from by_station
    union all
    select city, {{ add_months('last_month', 1) }}, 0, 0, 0, 1 from by_station

),

span as (

    select city, min(trip_month) as first_month, max(trip_month) as last_month
    from {{ ref('int_station_months') }} group by 1

)

select
    e.city,
    e.trip_month,
    sum(e.raw_opened) as raw_opened,
    sum(e.raw_closed) as raw_closed,
    sum(e.opened) as opened,
    sum(e.closed) as closed
from events as e
inner join span as s on s.city = e.city
where e.trip_month > {{ add_months('s.first_month', 1) }} and e.trip_month <= s.last_month
group by 1, 2
