-- Where bikes pile up or run out: departures, arrivals and the difference per station and month.
select
    concat(m.city, ':', m.current_id) as station_key,
    s.city,
    s.trip_month,
    sum(s.departures) as departures,
    sum(s.arrivals) as arrivals,
    sum(s.arrivals) - sum(s.departures) as net_arrivals
from {{ ref('int_station_months') }} as s
inner join {{ ref('int_station_map') }} as m on m.city = s.city and m.station_id = s.station_id
group by m.city, m.current_id, s.city, s.trip_month
