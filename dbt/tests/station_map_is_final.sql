-- A current id must not itself have a successor.
select m.*
from {{ ref('int_station_map') }} as m
inner join {{ ref('int_station_successors') }} as s on s.city = m.city and s.old_id = m.current_id
