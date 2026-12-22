-- Finds stations whose id was replaced. Chicago renumbered all of its stations in June 2025;
-- without this step every station there looks closed and re-opened, and no trend survives.
--
-- Two ids are the same place when one starts as the other stops AND either
--   * the old id's last name is the new id's first or current name, within 250 m, or
--   * they are within 30 m (renamed at the same spot).
-- Each id is used at most once on each side.

with pairs as (

    select
        earlier.city,
        earlier.station_id as old_id,
        later.station_id as new_id,
        earlier.name_key <> ''
            and earlier.name_key in (later.first_name_key, later.name_key) as name_match,
        {{ metres_between('earlier.lat', 'earlier.lng', 'later.lat', 'later.lng') }} as metres
    from {{ ref('int_station_ids') }} as earlier
    inner join {{ ref('int_station_ids') }} as later
        on later.city = earlier.city
        and later.station_id <> earlier.station_id
        and later.first_month > earlier.first_month
        and later.first_month >= earlier.last_month
        and later.first_month <= {{ add_months('earlier.last_month', 6) }}
        and abs(later.lat - earlier.lat) < 0.003
        and abs(later.lng - earlier.lng) < 0.004

),

candidates as (

    select * from pairs
    where (name_match and metres <= 250) or metres <= 30

),

ranked as (

    select
        *,
        row_number() over (
            partition by city, old_id order by case when name_match then 0 else 1 end, metres, new_id
        ) as rank_for_old,
        row_number() over (
            partition by city, new_id order by case when name_match then 0 else 1 end, metres, old_id
        ) as rank_for_new
    from candidates

)

select city, old_id, new_id, name_match, metres
from ranked
where rank_for_old = 1 and rank_for_new = 1
