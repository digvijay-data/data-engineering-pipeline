# Data Engineering Pipeline: 26 million real trips, checked before they reach a dashboard

[![CI](https://github.com/digvijay-data/data-engineering-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/digvijay-data/data-engineering-pipeline/actions/workflows/ci.yml)
![Airflow](https://img.shields.io/badge/Airflow-3.4-017CEE)
![dbt](https://img.shields.io/badge/dbt-1.12-FF694B)
![BigQuery](https://img.shields.io/badge/warehouse-BigQuery%20%7C%20DuckDB-4285F4)
![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-blue)
![License](https://img.shields.io/badge/license-MIT-green)

A daily pipeline that collects trip files from three bike-share operators and weather from NOAA, checks every file before loading it, builds tested analytics tables with dbt, and sends a plain-English alert when the data looks wrong.

![Demo](docs/screenshots/demo.gif)

## The business problem

A dashboard can be wrong without any error message. A supplier renames its ids, a file arrives half empty, a time zone changes, and the numbers still load. Someone notices weeks later, after decisions were made on them.

It happened four times in the public files this project uses. Loaded directly, they would have told you:

| What the raw files say | What really happened |
|---|---|
| Chicago closed 1,354 stations and opened 1,262 in June 2025 | The operator replaced every station id. After matching: 60 closed, 97 opened |
| Washington DC stations got much busier in August 2025 | The share of trips with no start station fell from 29% to 14%. More trips name a station |
| 469 trips ended before they began | Clocks went back. Times are local, with no time zone |
| 117 trips appear twice, and no trip ran past midnight on 31 March or 30 September 2026 | The operators changed which monthly file overnight trips go into, then changed back, then changed again |

## The solution

![Architecture](docs/architecture.png)

| Step | What it does |
|---|---|
| **Find** | Lists each operator's bucket daily and compares checksums, so new files *and* silently replaced old files are picked up |
| **Check** | Verifies the archive and its columns, then runs 17 checks: ids, dates, positions, missing days, volume against last year, trips by hour of day, a clock that moved, station ids, and more. A bad file is blocked and the old data stays |
| **Load** | One city-month is swapped in a single atomic step. Rerunning never double counts (tested) |
| **Model** | dbt removes duplicates, works out real trip lengths across clock changes, and links renumbered stations. Only affected months are rebuilt |
| **Test** | 19 dbt data tests, including "every raw row is accounted for", and 3 unit tests on the tricky logic |
| **Alert** | Slack, email or a local outbox. Each problem is sent once and says what it means |
| **Explain** | Quiet days are compared with that day's weather and holidays. Only unexplained ones raise an alert |

## Results

**Full history, run by Airflow into an empty warehouse** (4-core machine, DuckDB, files already downloaded):

| | |
|---|---|
| Data | 69 monthly files, 26,423,947 trips, January 2025 to November 2026 |
| Full build | 4 min 21 s, all checks and tests included |
| Daily run with nothing new | about 17 s |
| Untouched real files | 57 passed, 12 loaded with a warning, 0 blocked |
| Chicago station ids matched | 1,294 of the 1,354 retired in the switch, covering 98.7% of their rides |

**Does the gate work?** Nine real files were broken in 19 ways, and each broken copy was judged as the pipeline would judge it. **154 of 165 were caught** (`rideflow evaluate`):

| Fault | Caught |
|---|---|
| Cut-off download, error page, renamed column | 27 of 27 |
| Missing days, repeated rows, wrong month's file | 27 of 27 |
| UTC times, mixed date formats, swapped coordinates, swapped times | 36 of 36 |
| Renamed categories, empty end times, ids rounded by a spreadsheet | 21 of 21 |
| Stations blanked or renumbered (loads, with a warning) | 18 of 18 |
| Times one hour late or one hour early | 18 of 18 |
| Half of the trips missing, spread evenly | 7 of 9 |
| 5% of trips missing, spread evenly | 0 of 9 |

The last one is a real blind spot. Ridership moves more than 5% from month to month anyway, so catching it needs a control total from the source.

The first version caught only 1 of 9 files with times one hour late. A new check now slides the whole day hour by hour and asks where it fits last month best. All 66 pairs of real months fit best where they are, and every shifted copy fits better somewhere else. The check was written after that gap was known, so this row is not a surprise test. The limits were set with this file history in view, so expect a few more false warnings on a new source.

## Screenshots

| | |
|---|---|
| **Pipeline health** ![Health](docs/screenshots/01_pipeline_health.png) | **What it caught** ![Findings](docs/screenshots/02_what_it_caught.png) |
| **Gate test** ![Gate](docs/screenshots/03_gate_test.png) | **Ridership and weather** ![Ridership](docs/screenshots/04_ridership.png) |
| **Stations** ![Stations](docs/screenshots/05_stations.png) | **The Airflow run** ![Airflow](docs/screenshots/06_airflow.png) |

## Run it

```bash
git clone https://github.com/digvijay-data/data-engineering-pipeline.git
cd data-engineering-pipeline
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[app,dev]"

streamlit run app/streamlit_app.py    # dashboard, works straight away on the included summaries
make demo                             # three months of the smallest city, about 11 MB
make full                             # everything, about 1 GB of downloads
pytest                                # tests use made-up files, no network needed
```

With Airflow: `docker compose up --build`, then open http://localhost:8080.

Useful commands: `rideflow ingest --city chicago --start 2026-01`, `rideflow transform`, `rideflow notify`, `rideflow dbt -- docs generate`.

## Use it for your own data

- **Another city or client in the same format:** one entry in `config/cities.yml` and one line in dbt. See [docs/ONBOARDING.md](docs/ONBOARDING.md).
- **BigQuery:** set three environment variables. See [docs/BIGQUERY.md](docs/BIGQUERY.md).
- **Why it is built this way**, and the mistakes found on the way: [docs/DECISIONS.md](docs/DECISIONS.md).

## Tables

| Table | One row per | Use |
|---|---|---|
| `marts.fct_trips` | valid trip | Any trip analysis, with real durations and stable station keys |
| `marts.dim_station` | physical station | Current name, position, former id |
| `marts.mart_daily_city` | city and day | Ridership, weather, holiday, normal level, reason for unusual days |
| `marts.mart_station_month` | station and month | Where bikes run out or pile up |
| `marts.mart_station_churn` | city and month | Stations opened and closed, on raw ids and after matching |
| `marts.mart_data_quality` | city and month | What was removed, corrected or flagged |
| `ops.*` | | File log, every check result, alerts sent |

## What has and has not been tested

- The full history ran end to end on DuckDB, scheduled by a real Airflow 3.4.
- The BigQuery SQL runs in CI on the open-source emulator, which uses Google's SQL analyser, and gives the same answers as DuckDB on a small data set. It has **not** been run on a live Google Cloud project, and the emulator cannot test partition overwrites or cost.
- Slack and email messages are covered by tests, not by a live workspace or mail server.
- Of the 30 stations matched by position alone (different names within 30 m), a few are doubtful, such as overflow racks and workshop test docks.
- 4,981 trips during a clock change cannot be settled from the file. They get the shorter reading and stay flagged.

## Live demo

The dashboard is ready for Streamlit Community Cloud: main file `app/streamlit_app.py`, Python 3.12.

## Data and licence

Trip data: [Divvy](https://divvybikes.com/system-data), [Capital Bikeshare](https://capitalbikeshare.com/system-data) and [Citi Bike](https://citibikenyc.com/system-data) (New Jersey files), each under the operator's own data licence. Those licences do not allow re-publishing the trips as a data set, so this repository holds only daily and monthly summaries; the pipeline downloads the files from the source. Weather: NOAA GHCN-Daily, public domain. This project is not affiliated with or endorsed by any operator.

Code: [MIT](LICENSE).
