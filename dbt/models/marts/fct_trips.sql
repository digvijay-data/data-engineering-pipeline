{{ config(materialized='view') }}
-- Clean trips for analysis. A view, so a newly discovered station renumbering applies to all of
-- history at once without rewriting it.
select
    t.city,
    t.ride_id,
    t.trip_month,
    t.trip_date,
    t.started_at,
    t.ended_at,
    t.started_at_utc,
    t.ended_at_utc,
    t.duration_seconds,
    t.clock_change,
    t.bike_type,
    t.rider_type,
    case when s.current_id is not null then concat(t.city, ':', s.current_id) end as start_station_key,
    case when e.current_id is not null then concat(t.city, ':', e.current_id) end as end_station_key,
    t.start_lat,
    t.start_lng,
    t.end_lat,
    t.end_lng,
    t.is_not_returned
from {{ ref('int_trips') }} as t
left join {{ ref('int_station_map') }} as s on s.city = t.city and s.station_id = t.start_station_id
left join {{ ref('int_station_map') }} as e on e.city = t.city and e.station_id = t.end_station_id
where t.row_status = 'valid' and not t.is_false_start
