-- Published id -> the id we report under. Follows up to three renumberings in a row
-- (tests/station_map_is_final.sql fails if a longer chain ever appears).
select
    i.city,
    i.station_id,
    coalesce(s3.new_id, s2.new_id, s1.new_id, i.station_id) as current_id
from {{ ref('int_station_ids') }} as i
left join {{ ref('int_station_successors') }} as s1 on s1.city = i.city and s1.old_id = i.station_id
left join {{ ref('int_station_successors') }} as s2 on s2.city = i.city and s2.old_id = s1.new_id
left join {{ ref('int_station_successors') }} as s3 on s3.city = i.city and s3.old_id = s2.new_id
