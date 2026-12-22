-- What the pipeline changed, per city and month. Every number on a dashboard can be traced to this.
select
    city,
    trip_month,
    count(*) as rows_in_files,
    sum(case when row_status = 'valid' then 1 else 0 end) as valid_trips,
    sum(case when row_status = 'duplicate' then 1 else 0 end) as duplicates,
    sum(case when row_status not in ('valid', 'duplicate') then 1 else 0 end) as rejected,
    sum(case when row_status = 'valid' and is_false_start then 1 else 0 end) as false_starts,
    sum(case when row_status = 'valid' and is_not_returned then 1 else 0 end) as not_returned,
    sum(case when row_status = 'valid' and clock_change = 'corrected' then 1 else 0 end) as clock_corrected,
    sum(case when row_status = 'valid' and clock_change = 'ambiguous' then 1 else 0 end) as clock_ambiguous,
    sum(case when row_status = 'valid' and start_station_id is null then 1 else 0 end) as no_start_station
from {{ ref('int_trips') }}
group by 1, 2
