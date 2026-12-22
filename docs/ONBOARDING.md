# Adding a source

For an operator that publishes the same trip format (most Lyft-run systems do):

1. Add an entry to `config/cities.yml`: bucket, file name pattern, time zone, nearest NOAA station, bounding box.
2. Add the table name `trips_<city key>` to `dbt/models/staging/sources.yml`.
3. Run `rideflow ingest --city <key>` and read the result of each check. Files load oldest first, because each month is compared with the ones before it.
4. Run `rideflow run --full-refresh` once, so the new city's history enters the monthly tables. After that the daily DAG picks it up by itself: it reads the same config file.

For a different format, map its columns to the 13 names in `src/rideflow/source.py` before `to_parquet`. Everything after that point stays the same.

## Questions to ask before trusting a new source

- What makes a row unique, and can the same row be delivered twice?
- Which time zone are the times in? What happens on the day clocks change?
- Can a file be replaced after it is published?
- Can ids be reused or renumbered? Is there a second way to recognise the same thing?
- What does an empty field mean? Here, no start station means an electric bike parked in the street, not an error.
- Does the supplier filter anything out? Citi Bike removes trips under a minute and the other two do not, so the models drop them everywhere to keep cities comparable.
- Is there a control total to compare with? Without one, a small, evenly spread loss cannot be seen.

## When a file is blocked

1. The alert names the city, the month and the reason. Details: `select * from ops.check_results where status = 'block'`.
2. The month's earlier data, if any, is still in place, so dashboards keep working.
3. If the file is wrong, ask the supplier for a new one. It is picked up on the next run because its checksum changes.
4. If the file is right and the rule is too strict, change the limit in `config/cities.yml` and run `rideflow ingest --city <key> --start YYYY-MM --end YYYY-MM --force`.
