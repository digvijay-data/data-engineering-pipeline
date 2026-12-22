-- One row per published station id: its latest name, typical position and active months.
-- The first name matters too: Chicago's busiest station changed id first and name later, so only
-- the first name under the new id links it to the old one.
with per_name as (

    select
        *,
        departures + arrivals as visits,
        row_number() over (
            partition by city, station_id order by trip_month desc, departures + arrivals desc, station_name
        ) as recency,
        row_number() over (
            partition by city, station_id order by trip_month, departures + arrivals desc, station_name
        ) as seniority
    from {{ ref('int_station_months') }}

)

select
    city,
    station_id,
    max(case when recency = 1 then station_name end) as station_name,
    {{ station_name_key("max(case when recency = 1 then station_name end)") }} as name_key,
    {{ station_name_key("max(case when seniority = 1 then station_name end)") }} as first_name_key,
    sum(lat * visits) / sum(case when lat is not null then visits end) as lat,
    sum(lng * visits) / sum(case when lng is not null then visits end) as lng,
    min(trip_month) as first_month,
    max(trip_month) as last_month,
    sum(visits) as visits
from per_name
group by 1, 2
