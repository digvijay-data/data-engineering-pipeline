# Running on BigQuery

```bash
pip install -e ".[bigquery]"
gcloud auth application-default login
export RIDEFLOW_TARGET=bigquery GCP_PROJECT=your-project BQ_LOCATION=US
rideflow run
```

For a server, use a service account with the roles *BigQuery Data Editor*, *BigQuery Job User* and *BigQuery User*, and set `BQ_AUTH_METHOD=service-account` and `GOOGLE_APPLICATION_CREDENTIALS`.

The code creates the datasets `raw`, `ops`, `staging`, `intermediate` and `marts`.

## How cost is kept low

- Files go in through load jobs, which BigQuery does not charge for.
- Raw tables are partitioned by file month, and the trip table by trip month and clustered by city.
- The months to rebuild are worked out first and written into the query as plain dates, so BigQuery can skip all other partitions.
- `maximum_bytes_billed` in `dbt/profiles.yml` stops any single query above 20 GB.
- `rows_reconcile` and the uniqueness test on trips read whole columns on every run. If that matters at your size, limit them to recent months.

## What is different from DuckDB

| | DuckDB | BigQuery |
|---|---|---|
| Swap a month | delete + insert in one transaction | overwrite one partition (`table$YYYYMM`) |
| Monthly models | `delete+insert` | `insert_overwrite` |
| Cities in parallel | no, one writer | yes |
| Median | exact | approximate (`approx_quantiles`) |

The SQL differences live in `dbt/macros/dialect.sql`.

This path is tested on the [open-source emulator](https://github.com/goccy/bigquery-emulator), not on a live project. The emulator has no partitions, so run one month first and check the partitions it wrote.
