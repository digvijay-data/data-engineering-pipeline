"""Export the small, aggregated tables the public dashboard demo runs on.

Only monthly and daily summaries leave the warehouse: the operators' licences do not allow
re-publishing the trip files themselves.
"""

from __future__ import annotations

import duckdb

from .config import Settings

TABLES = {
    "daily_city": "select * from marts.mart_daily_city",
    "data_quality": "select * from marts.mart_data_quality",
    "station_churn": "select * from marts.mart_station_churn",
    "stations": "select * exclude (visits), visits::bigint as visits from marts.dim_station",
    "successors": "select * from intermediate.int_station_successors",
    "station_month": "select station_key, city, trip_month, departures::integer as departures, "
    "arrivals::integer as arrivals from marts.mart_station_month "
    "where trip_month >= (select max(trip_month) from marts.mart_station_month) "
    "- interval 11 month",
    "file_log": "select * from ops.file_log",
    "check_results": "select * from ops.check_results",
    "alerts": "select * from ops.alerts",
}


def export(settings: Settings) -> dict[str, int]:
    if settings.target != "duckdb":
        raise RuntimeError("The demo snapshot is exported from the DuckDB target")
    out = settings.home / "data" / "demo"
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(settings.duckdb_path), read_only=True)
    counts = {}
    try:
        for name, sql in TABLES.items():
            path = out / f"{name}.parquet"
            con.execute(f"copy ({sql}) to '{path}' (format parquet, compression zstd)")
            counts[name] = con.execute(f"select count(*) from '{path}'").fetchone()[0]
    finally:
        con.close()
    return counts
