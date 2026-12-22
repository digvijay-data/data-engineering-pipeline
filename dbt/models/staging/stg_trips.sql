-- One shape for every city. Types are set here, and a value that does not fit becomes null
-- (and is counted later) instead of failing the load.
{% for c in var('cities') %}
select
    '{{ c.key }}' as city,
    ride_id,
    lower(rideable_type) as bike_type,
    lower(member_casual) as rider_type,
    {{ parse_local_ts('started_at') }} as started_at,
    {{ parse_local_ts('ended_at') }} as ended_at,
    start_station_id,
    start_station_name,
    end_station_id,
    end_station_name,
    {{ to_float('start_lat') }} as start_lat,
    {{ to_float('start_lng') }} as start_lng,
    {{ to_float('end_lat') }} as end_lat,
    {{ to_float('end_lng') }} as end_lng,
    _file_month,
    _source_file,
    _row_number,
    _loaded_at
from {{ source('raw', 'trips_' ~ c.key) }}
{% if not loop.last %}union all{% endif %}
{% endfor %}
