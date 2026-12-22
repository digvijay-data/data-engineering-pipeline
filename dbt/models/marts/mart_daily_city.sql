-- Daily ridership with weather, and a verdict on unusual days: is a dip explained by weather or a
-- holiday, or should someone check the data?
with trips as (

    select
        city,
        trip_date,
        count(*) as trips,
        sum(case when rider_type = 'member' then 1 else 0 end) as member_trips,
        sum(case when bike_type = 'electric_bike' then 1 else 0 end) as electric_trips,
        {{ median('case when not is_not_returned then duration_seconds end') }} / 60.0 as median_minutes,
        sum(case when is_not_returned then 1 else 0 end) as not_returned
    from {{ ref('int_trips') }}
    where row_status = 'valid' and not is_false_start
    group by 1, 2

),

-- a day with no trips must show up as zero, not vanish
spine as (

    select c.city, w.weather_date as trip_date
    from {{ ref('stg_cities') }} as c
    inner join {{ ref('stg_weather') }} as w on w.city = c.city
    inner join (
        select city, min({{ add_months('trip_month', 0) }}) as first_month, max(trip_date) as last_date
        from {{ ref('int_trips') }} where row_status = 'valid' group by 1
    ) as span on span.city = c.city and w.weather_date between span.first_month and span.last_date
    union distinct
    select city, trip_date from trips

),

days as (

    select
        s.city,
        s.trip_date,
        coalesce(t.trips, 0) as trips,
        coalesce(t.member_trips, 0) as member_trips,
        coalesce(t.electric_trips, 0) as electric_trips,
        t.median_minutes,
        coalesce(t.not_returned, 0) as not_returned,
        w.temp_max_c,
        w.temp_min_c,
        w.rain_mm,
        w.snowfall_mm,
        w.snow_depth_mm,
        h.holiday_name
    from spine as s
    left join trips as t on t.city = s.city and t.trip_date = s.trip_date
    left join {{ ref('stg_weather') }} as w on w.city = s.city and w.weather_date = s.trip_date
    left join {{ ref('us_holidays') }} as h on h.holiday_date = s.trip_date
    where s.trip_date >= {{ "date '" ~ var('first_day', '2025-01-01') ~ "'" }}

),

history as (

    select
        *,
        lag(trips, 7) over (partition by city order by trip_date) as w1,
        lag(trips, 14) over (partition by city order by trip_date) as w2,
        lag(trips, 21) over (partition by city order by trip_date) as w3,
        lag(trips, 28) over (partition by city order by trip_date) as w4,
        lag(temp_max_c, 7) over (partition by city order by trip_date) as t1,
        lag(temp_max_c, 14) over (partition by city order by trip_date) as t2,
        lag(temp_max_c, 21) over (partition by city order by trip_date) as t3,
        lag(temp_max_c, 28) over (partition by city order by trip_date) as t4
    from days

),

expected as (

    select
        *,
        -- median of the same weekday in the last four weeks
        (w1 + w2 + w3 + w4 - least(w1, w2, w3, w4) - greatest(w1, w2, w3, w4)) / 2.0 as expected_trips,
        temp_max_c - (t1 + t2 + t3 + t4) / 4.0 as temp_vs_recent_c
    from history

),

rated as (

    select *, case when expected_trips > 0 then trips / expected_trips end as trips_vs_expected
    from expected

)

select
    city,
    trip_date,
    {{ month_start('trip_date') }} as trip_month,
    trips,
    member_trips,
    electric_trips,
    median_minutes,
    not_returned,
    temp_max_c,
    temp_min_c,
    rain_mm,
    snowfall_mm,
    snow_depth_mm,
    holiday_name,
    expected_trips,
    trips_vs_expected,
    case
        when trips_vs_expected is null then 'no baseline'
        when trips_vs_expected between 0.5 and 1.75 then 'normal'
        when trips_vs_expected < 0.5 and (snowfall_mm >= 10 or snow_depth_mm >= 50) then 'snow'
        when trips_vs_expected < 0.5 and rain_mm >= 5 then 'rain'
        when trips_vs_expected < 0.5 and holiday_name is not null then 'holiday'
        when trips_vs_expected < 0.5 and (temp_vs_recent_c <= -5 or temp_max_c <= 0) then 'cold'
        when trips_vs_expected > 1.75 and temp_vs_recent_c >= 3 then 'warm'
        when trips_vs_expected > 1.75 then 'rebound'
        else 'check data'
    end as day_type
from rated
