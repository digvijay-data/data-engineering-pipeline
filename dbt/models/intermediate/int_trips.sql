{{ monthly_config() }}
{%- set months = months_to_build(this) %}

-- Every raw row lands here exactly once, with a verdict. Nothing is silently dropped:
-- valid + duplicate + rejected always equals the rows in the files (tests/rows_reconcile.sql).

with source_rows as (

    select
        t.*,
        coalesce({{ month_start('t.started_at') }}, t._file_month) as trip_month,
        c.timezone, c.south, c.west, c.north, c.east
    from {{ ref('stg_trips') }} as t
    inner join {{ ref('stg_cities') }} as c on c.city = t.city
    {% if months is not none %}
    -- a trip month can appear in its own file or the next one
    where t._file_month in ({{ date_list(months) }})
        or t._file_month in (
            {%- if months %}{% for m in months %}{{ add_months("date '" ~ m ~ "'", 1) }}{{ ', ' if not loop.last }}{% endfor %}
            {%- else %}date '1900-01-01'{% endif %})
    {% endif %}

),

ranked as (

    select
        *,
        row_number() over (
            partition by city, coalesce(ride_id, concat(_source_file, '#', cast(_row_number as {{ dbt.type_string() }})))
            order by _file_month desc, _row_number
        ) as copy_number
    from source_rows
    {% if months is not none %}
    where trip_month in ({{ date_list(months) }})
    {% endif %}

),

-- The files give local wall-clock time with no offset. When clocks go back, 1:00 to 2:00 happens
-- twice, so a trip can seem to end before it starts. *_utc_a is the first reading of that hour
-- and *_utc_b the second; on every other hour of the year they are equal.
utc_guess as (

    select
        *,
        {{ to_utc('started_at', 'timezone') }} as start_utc,
        {{ to_utc('ended_at', 'timezone') }} as end_utc
    from ranked

),

utc_both as (

    select
        *,
        case when {{ to_local(add_hours('start_utc', -1), 'timezone') }} = started_at
            then {{ add_hours('start_utc', -1) }} else start_utc end as start_utc_a,
        case when {{ to_local(add_hours('start_utc', 1), 'timezone') }} = started_at
            then {{ add_hours('start_utc', 1) }} else start_utc end as start_utc_b,
        case when {{ to_local(add_hours('end_utc', -1), 'timezone') }} = ended_at
            then {{ add_hours('end_utc', -1) }} else end_utc end as end_utc_a,
        case when {{ to_local(add_hours('end_utc', 1), 'timezone') }} = ended_at
            then {{ add_hours('end_utc', 1) }} else end_utc end as end_utc_b
    from utc_guess

),

resolved as (

    select
        *,
        -- When the clock alone cannot tell, take the reading that makes the trip shortest: a ride
        -- from 1:50 to 2:10 is far more likely to be 20 minutes than 80. Such rows stay flagged.
        case when end_utc_a = end_utc_b and end_utc_a >= start_utc_b then start_utc_b
            else start_utc_a end as started_at_utc,
        -- the end can only be the second 1:xx if reading it as the first puts it before the start
        case when end_utc_a < start_utc_a then end_utc_b else end_utc_a end as ended_at_utc,
        {{ seconds_between('started_at', 'ended_at') }} as clock_seconds
    from utc_both

),

judged as (

    select
        *,
        {{ seconds_between('started_at_utc', 'ended_at_utc') }} as duration_seconds,
        case
            when copy_number > 1 then 'duplicate'
            when ride_id is null then 'missing_ride_id'
            when started_at is null or ended_at is null then 'bad_timestamp'
            when ended_at_utc < started_at_utc then 'ends_before_start'
            when start_lat not between south and north or start_lng not between west and east
                then 'outside_city'
            else 'valid'
        end as row_status,
        -- one of the two times is in the repeated hour and nothing in the row says which pass
        case
            when ended_at < started_at then 'corrected'
            when start_utc_a <> start_utc_b or end_utc_a <> end_utc_b then 'ambiguous'
            when {{ seconds_between('started_at_utc', 'ended_at_utc') }} <> clock_seconds then 'corrected'
            else 'none'
        end as clock_change
    from resolved

)

select
    city,
    trip_month,
    ride_id,
    row_status,
    bike_type,
    rider_type,
    started_at,
    ended_at,
    cast(started_at as date) as trip_date,
    started_at_utc,
    ended_at_utc,
    duration_seconds,
    clock_seconds,
    clock_change,
    -- one operator removes trips under a minute before publishing, the other two do not
    duration_seconds < 60 as is_false_start,
    duration_seconds >= 86400 as is_not_returned,
    start_station_id,
    start_station_name,
    end_station_id,
    end_station_name,
    start_lat,
    start_lng,
    end_lat,
    end_lng,
    _file_month,
    _source_file,
    _row_number,
    _loaded_at
from judged
