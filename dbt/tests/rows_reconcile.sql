-- Rows in the raw tables must equal rows in int_trips, per city and file.
with raw_counts as (
    select city, _source_file, count(*) as n from {{ ref('stg_trips') }} group by 1, 2
),
built as (
    select city, _source_file, count(*) as n from {{ ref('int_trips') }} group by 1, 2
)
select r.city, r._source_file, r.n as raw_rows, b.n as built_rows
from raw_counts as r
left join built as b on b.city = r.city and b._source_file = r._source_file
where coalesce(b.n, 0) <> r.n
