{{ monthly_config() }}
{%- set months = months_to_build(this) %}

-- Departures and arrivals per published station id and month. Small enough that everything about
-- stations can be recomputed from it on every run, without touching the trips again.

with visits as (

    select city, trip_month, start_station_id as station_id, start_station_name as station_name,
        start_lat as lat, start_lng as lng, 1 as departures, 0 as arrivals, _loaded_at
    from {{ ref('int_trips') }}
    where row_status = 'valid' and start_station_id is not null
        {% if months is not none %}and trip_month in ({{ date_list(months) }}){% endif %}

    union all

    select city, trip_month, end_station_id, end_station_name,
        end_lat, end_lng, 0, 1, _loaded_at
    from {{ ref('int_trips') }}
    where row_status = 'valid' and end_station_id is not null
        {% if months is not none %}and trip_month in ({{ date_list(months) }}){% endif %}

)

select
    city,
    trip_month,
    station_id,
    station_name,
    avg(lat) as lat,
    avg(lng) as lng,
    sum(departures) as departures,
    sum(arrivals) as arrivals,
    max(_loaded_at) as _loaded_at
from visits
group by 1, 2, 3, 4
