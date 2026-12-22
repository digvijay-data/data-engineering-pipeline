{{ config(materialized='view') }}
-- Rows kept out of the marts, with the reason and where to find them in the source file.
select city, trip_month, row_status as reason, ride_id, started_at, ended_at,
    start_lat, start_lng, _source_file, _row_number
from {{ ref('int_trips') }}
where row_status not in ('valid', 'duplicate')
