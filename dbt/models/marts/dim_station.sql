-- One row per physical station, with every id it has ever been published under.
with members as (

    select m.current_id, i.*,
        row_number() over (partition by i.city, m.current_id order by i.last_month desc, i.visits desc) as recency
    from {{ ref('int_station_map') }} as m
    inner join {{ ref('int_station_ids') }} as i on i.city = m.city and i.station_id = m.station_id

)

select
    concat(city, ':', current_id) as station_key,
    city,
    current_id as station_id,
    max(case when recency = 1 then station_name end) as station_name,
    max(case when recency = 1 then lat end) as lat,
    max(case when recency = 1 then lng end) as lng,
    min(first_month) as first_month,
    max(last_month) as last_month,
    cast(count(*) as {{ dbt.type_int() }}) as id_count,
    max(case when station_id <> current_id then station_id end) as former_id,
    sum(visits) as visits
from members
group by city, current_id
