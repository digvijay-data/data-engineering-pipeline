# Decisions, and mistakes found on the way

**Check before loading, not after.** Once a bad file is in the warehouse, someone has already queried it. The gate works on the downloaded file and compares it with stored profiles of earlier months.

**Block or warn?** Block when the data would be wrong. Warn when it is right but its meaning changed, such as new station ids. If everything blocks, people learn to override it.

**Read every column as text.** From October 2026 trip ids contain digits only. A loader that guesses types would turn the column into numbers half way through history, and a spreadsheet would round them.

**Daily schedule for monthly files.** Publish dates move and old files can be replaced. Checking costs one request per city.

**dbt in its own environment.** Airflow and dbt pin conflicting versions of the same packages. Airflow only runs commands, so either can be upgraded alone.

**`fct_trips` is a view.** When a station renumbering is discovered, all of history follows at once, without rewriting 26 million rows.

**A failed city does not stop the others.** The models run if at least one ingest worked, alerts always go out, and a last task turns the run red so a failure cannot look like success.

## Mistakes the data exposed

1. **The gate blocked a correct file.** Jersey City had no trips at all on 23 February 2026. The rule said "every day must have trips". The weather table explained it: 61 cm of snow in two days. One empty day is now a warning and two or more block.
2. **The busiest station in Chicago was not matched.** It got its new id first and its new name (Navy Pier) later, so comparing current names missed it. The matcher now also uses the first name seen under the new id. That took the matched share of rides from 96% to 98.7%.
3. **Ambiguous clock-change trips were an hour too long.** A ride from 1:50 to 2:10 can be 20 or 80 minutes. The first version always took the first reading of 1:50. It now takes the shorter one and flags the row.
4. **SQL that worked on DuckDB failed on BigQuery.** A table alias called `new` is a reserved word there. The emulator test caught it.
5. **A clock one hour off went through the gate.** The old rule compared the share of trips per hour with last month, and one hour moves too little to stand out from normal change. Making that rule stricter would have blocked good files. The new check asks a different question: does this month fit last month better if every trip is moved by whole hours? For real files the answer was no in all 66 pairs of months.
