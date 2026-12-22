"""Daily weather per city from NOAA's public GHCN-Daily archive."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import requests

from .source import session

URL = "https://noaa-ghcn-pds.s3.amazonaws.com/csv/by_station/{station}.csv"
ELEMENTS = ("TMAX", "TMIN", "PRCP", "SNOW", "SNWD", "AWND")


def fetch(station: str, landing: Path, http: requests.Session | None = None) -> Path:
    path = landing / "weather" / f"{station}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    response = (http or session()).get(URL.format(station=station), timeout=120)
    response.raise_for_status()
    path.write_bytes(response.content)
    return path


def to_parquet(csvs: list[Path], out: Path, start: date) -> int:
    """Long format, as published. NOAA's own quality flag is kept so dbt can drop bad readings."""
    out.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    try:
        con.execute(
            f"""
            copy (
                select column0 as station_id,
                    cast(strptime(column1, '%Y%m%d') as date) as observed_on,
                    column2 as element,
                    try_cast(column3 as double) as value,
                    nullif(trim(column5), '') as quality_flag,
                    cast(now() at time zone 'UTC' as timestamp) as _loaded_at
                from read_csv(?, header = false, skip = 1, all_varchar = true,
                    names = ['column0','column1','column2','column3','column4','column5',
                             'column6','column7'])
                where column2 in {ELEMENTS} and column1 >= '{start:%Y%m%d}'
            ) to '{str(out).replace("'", "''")}' (format parquet, compression zstd)
            """,
            [[str(p) for p in csvs]],
        )
        return con.execute("select count(*) from read_parquet(?)", [str(out)]).fetchone()[0]
    finally:
        con.close()
