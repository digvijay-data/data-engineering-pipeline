-- Matching stations may move trips between ids but never lose or invent any.
with before_match as (select sum(departures) as d, sum(arrivals) as a from {{ ref('int_station_months') }}),
after_match as (select sum(departures) as d, sum(arrivals) as a from {{ ref('mart_station_month') }})
select * from before_match as b cross join after_match as x where b.d <> x.d or b.a <> x.a
