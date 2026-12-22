{{ config(severity='warn') }}
-- Days far below normal with no weather or holiday to explain it.
select city, trip_date, trips, expected_trips from {{ ref('mart_daily_city') }} where day_type = 'check data'
