-- One row per city and day. NOAA stores tenths of a degree and tenths of a millimetre, and marks
-- readings that failed its own quality control; those are dropped.
select
    c.city,
    w.observed_on as weather_date,
    max(case when w.element = 'TMAX' then w.value / 10 end) as temp_max_c,
    max(case when w.element = 'TMIN' then w.value / 10 end) as temp_min_c,
    max(case when w.element = 'PRCP' then w.value / 10 end) as rain_mm,
    max(case when w.element = 'SNOW' then w.value end) as snowfall_mm,
    max(case when w.element = 'SNWD' then w.value end) as snow_depth_mm
from {{ source('raw', 'weather') }} as w
inner join {{ ref('stg_cities') }} as c on c.weather_station = w.station_id
where w.quality_flag is null
group by 1, 2
